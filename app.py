import os
import json
import asyncio
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, FileResponse
from fastapi import UploadFile, File, Form, HTTPException
import uuid
import shutil
import pandas as pd
import traceback

app = FastAPI(title="PINN Pipeline API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static mounts
app.mount("/frontend", StaticFiles(directory="frontend", html=True), name="frontend")
app.mount("/images", StaticFiles(directory="."), name="images")

# Ensure uploads directory exists
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ── Smart CSV Parser ──────────────────────────────────────────────────────
import re

def _smart_parse_csv(file_path: str):
    """
    Parse well-sensor CSVs that have non-standard layouts:
      - Comment / blank rows before the real header
      - Header row containing MD(m) and Pressure (psi) at an arbitrary offset
      - Sidebar metadata (THP, GOR, WC, Tubing ID, Depth) embedded in extra columns
    Returns (df, md_col, press_col, extracted_params) or raises ValueError.
    """
    # Patterns to match column names (case-insensitive)
    MD_PATTERNS = re.compile(r'(?:^|\b)(MD|Measured\s*Depth|Depth)', re.IGNORECASE)
    PRESS_PATTERNS = re.compile(r'(?:^|\b)(Pressure|Press|Pres)', re.IGNORECASE)

    # ── Step 1: find header row by scanning raw text ──
    raw_df = pd.read_csv(file_path, header=None, dtype=str, keep_default_na=False)
    header_row_idx = None
    md_col_idx = None
    press_col_idx = None

    for row_idx in range(min(10, len(raw_df))):  # only scan first 10 rows
        for col_idx, cell in enumerate(raw_df.iloc[row_idx]):
            cell_str = str(cell).strip()
            if MD_PATTERNS.search(cell_str) and md_col_idx is None:
                md_col_idx = col_idx
                header_row_idx = row_idx
            if PRESS_PATTERNS.search(cell_str) and press_col_idx is None:
                press_col_idx = col_idx
                if header_row_idx is None:
                    header_row_idx = row_idx
        if md_col_idx is not None and press_col_idx is not None:
            break

    if md_col_idx is None or press_col_idx is None:
        raise ValueError("Could not find MD or Pressure columns in the first 10 rows.")

    # ── Step 2: re-read using the detected header row ──
    df = pd.read_csv(file_path, header=header_row_idx, dtype=str, keep_default_na=False)
    columns = df.columns.tolist()

    # Identify actual column names
    md_col = columns[md_col_idx] if md_col_idx < len(columns) else None
    press_col = columns[press_col_idx] if press_col_idx < len(columns) else None

    if md_col is None or press_col is None:
        raise ValueError("Column index mismatch after re-reading with detected header.")

    # Convert to numeric (coerce non-numeric to NaN)
    df[md_col] = pd.to_numeric(df[md_col], errors='coerce')
    df[press_col] = pd.to_numeric(df[press_col], errors='coerce')

    # ── Step 3: extract sidebar metadata ──
    extracted_params = {}
    for _, row in raw_df.iterrows():
        row_vals = [str(v).strip().lower() for v in row]
        row_raw = [str(v).strip() for v in row]
        for i, val in enumerate(row_vals):
            if 'thp' in val and i + 1 < len(row_raw):
                try: extracted_params['thp_psi'] = float(row_raw[i + 1])
                except: pass
            if 'gor' in val and i + 1 < len(row_raw):
                try: extracted_params['gor'] = float(row_raw[i + 1])
                except: pass
            if ('water cut' in val or val == 'wc' or 'wc,' in val) and i + 1 < len(row_raw):
                try: extracted_params['wc'] = float(row_raw[i + 1].replace('%', ''))
                except: pass
            if 'liquid rate' in val and i + 1 < len(row_raw):
                try: extracted_params['rate_blpd'] = float(row_raw[i + 1])
                except: pass
            if 'tubing id' in val and i + 1 < len(row_raw):
                try: extracted_params['tubing_id_inch'] = float(re.sub(r'[^\d.]', '', row_raw[i + 1]))
                except: pass
            if 'tubing depth' in val and i + 1 < len(row_raw):
                try: extracted_params['depth_m'] = float(re.sub(r'[^\d.]', '', row_raw[i + 1]))
                except: pass

    return df, md_col, press_col, extracted_params

@app.get("/")
async def root():
    return RedirectResponse(url="/frontend/index.html")

@app.post("/api/upload")
async def upload_files(files: List[UploadFile] = File(...)):
    session_id = str(uuid.uuid4())
    session_dir = os.path.join(UPLOAD_DIR, session_id)
    os.makedirs(session_dir, exist_ok=True)
    
    saved_files = []
    file_types = {}
    
    for file in files:
        file_path = os.path.join(session_dir, file.filename)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        saved_files.append(file.filename)
        
        ext = file.filename.lower().split('.')[-1]
        if ext == 'dev':
            file_types['dev'] = file.filename
        elif ext == 'csv':
            file_types['csv'] = file.filename
        elif ext in ['xlsx', 'xls']:
            file_types['pvt'] = file.filename
            
    return {"session_id": session_id, "files_saved": saved_files, "detected_types": file_types}

@app.get("/api/validate/{session_id}")
async def validate_session(session_id: str):
    session_dir = os.path.join(UPLOAD_DIR, session_id)
    if not os.path.exists(session_dir):
        raise HTTPException(status_code=404, detail="Session not found")
        
    validation_results = {}
    extracted_params = {}
    
    # Check what files we have
    files = os.listdir(session_dir)
    dev_file = next((f for f in files if f.lower().endswith('.dev')), None)
    csv_file = next((f for f in files if f.lower().endswith('.csv')), None)
    pvt_file = next((f for f in files if f.lower().endswith('.xlsx') or f.lower().endswith('.xls')), None)
    
    # 1. Validate DEV File
    if dev_file:
        try:
            # Simplistic validation: should be space-separated, with MD, X, Y, Z, TVD columns
            import pandas as pd
            file_path = os.path.join(session_dir, dev_file)
            with open(file_path, 'r') as f:
                lines = f.readlines()
            
            data_start = 0
            for i, line in enumerate(lines):
                if not line.startswith('#') and line.strip():
                    data_start = i
                    break
            
            df = pd.read_csv(file_path, sep=r'\s+', skiprows=data_start, names=["MD", "X", "Y", "Z", "TVD"])
            if len(df) == 0:
                raise ValueError("File is empty or could not be parsed.")
                
            validation_results['dev'] = {
                "status": "valid",
                "filename": dev_file,
                "rows": len(df),
                "columns": ["MD", "X", "Y", "Z", "TVD"],
                "preview": df.head(10).fillna("").to_dict(orient="records")
            }
        except Exception as e:
            validation_results['dev'] = {
                "status": "invalid",
                "filename": dev_file,
                "error": str(e),
                "suggestion": "The .DEV file should be space-delimited text. The columns must represent: MD, X, Y, Z, TVD."
            }
    else:
        validation_results['dev'] = {"status": "missing", "filename": None}

    # 2. Validate CSV File
    if csv_file:
        try:
            file_path = os.path.join(session_dir, csv_file)
            df, md_col, press_col, csv_params = _smart_parse_csv(file_path)
            extracted_params.update(csv_params)

            # Build a clean preview with only MD + Pressure columns
            preview_df = df[[md_col, press_col]].dropna().head(10)
            # Rename for consistent frontend display
            preview_df = preview_df.rename(columns={md_col: "MD (m)", press_col: "Pressure (psi)"})

            validation_results['csv'] = {
                "status": "valid",
                "filename": csv_file,
                "rows": int(df[[md_col, press_col]].dropna().shape[0]),
                "columns": ["MD (m)", "Pressure (psi)"],
                "preview": preview_df.fillna("").to_dict(orient="records")
            }

        except ValueError as ve:
            validation_results['csv'] = {
                "status": "warning",
                "filename": csv_file,
                "error": str(ve),
                "suggestion": "Ensure your CSV has columns that clearly state 'MD' (Measured Depth) and 'Pressure'."
            }
        except Exception as e:
            validation_results['csv'] = {
                "status": "invalid",
                "filename": csv_file,
                "error": str(e),
                "suggestion": "Please ensure the file is a valid CSV and not corrupted."
            }
    else:
        validation_results['csv'] = {"status": "missing", "filename": None}
        
    # 3. Validate PVT Excel
    if pvt_file:
        try:
            file_path = os.path.join(session_dir, pvt_file)
            # Try to read sheet names
            xls = pd.ExcelFile(file_path)
            validation_results['pvt'] = {
                "status": "valid",
                "filename": pvt_file,
                "sheets": xls.sheet_names,
                "suggestion": "Valid Excel file detected. Ensure it follows the required EOS format."
            }
        except Exception as e:
            validation_results['pvt'] = {
                "status": "invalid",
                "filename": pvt_file,
                "error": str(e),
                "suggestion": "The file could not be read as an Excel document. Please check the format."
            }
    else:
        validation_results['pvt'] = {"status": "missing", "filename": None}
        
    return {
        "session_id": session_id,
        "validation": validation_results,
        "extracted_params": extracted_params
    }

@app.get("/api/download/sample/{file_type}")
async def download_sample(file_type: str):
    samples_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")
    if file_type == "dev":
        return FileResponse(os.path.join(samples_dir, "Sample_Well.DEV"), filename="Sample_Well.DEV")
    elif file_type == "csv":
        return FileResponse(os.path.join(samples_dir, "Sample_Well.csv"), filename="Sample_Well.csv")
    elif file_type == "pvt":
        return FileResponse(os.path.join(samples_dir, "Sample_PVT.xlsx"), filename="Sample_PVT.xlsx")
    raise HTTPException(status_code=404, detail="Sample not found")

@app.get("/api/preview/{session_id}")
async def get_preview_data(session_id: str):
    session_dir = os.path.join(UPLOAD_DIR, session_id)
    if not os.path.exists(session_dir):
        raise HTTPException(status_code=404, detail="Session not found")
        
    dev_data = {"md": [], "tvd": []}
    csv_data = {"md": [], "pressure": []}
    
    files = os.listdir(session_dir)
    dev_file = next((f for f in files if f.lower().endswith('.dev')), None)
    csv_file = next((f for f in files if f.lower().endswith('.csv')), None)
    
    if dev_file:
        try:
            file_path = os.path.join(session_dir, dev_file)
            with open(file_path, 'r') as f:
                lines = f.readlines()
            data_start = 0
            for i, line in enumerate(lines):
                if not line.startswith('#') and line.strip():
                    data_start = i
                    break
            df = pd.read_csv(file_path, sep=r'\s+', skiprows=data_start, names=["MD", "X", "Y", "Z", "TVD"])
            df_clean = df.dropna(subset=["MD", "TVD"])
            
            # Downsample if too large, but for charts we can send up to 500 points
            if len(df_clean) > 500:
                df_clean = df_clean.iloc[::len(df_clean)//500]
            dev_data["md"] = df_clean["MD"].tolist()
            dev_data["tvd"] = df_clean["TVD"].tolist()
        except: pass
        
    if csv_file:
        try:
            file_path = os.path.join(session_dir, csv_file)
            df, md_col, press_col, _ = _smart_parse_csv(file_path)
            df_clean = df[[md_col, press_col]].dropna()
            csv_data["md"] = df_clean[md_col].tolist()
            csv_data["pressure"] = df_clean[press_col].tolist()
        except: pass
        
    return {"dev": dev_data, "csv": csv_data}

class PipelineConfig(BaseModel):
    tubing_id_inch: float
    thp_psi: Optional[float] = None
    gor: Optional[float] = None
    wc: Optional[float] = None
    wells: list[str] = ["Well-01", "Well-02", "Well-03", "Well-04", "Well-05"]
    upload_session_id: Optional[str] = None

@app.post("/api/run")
async def run_pipeline(config: PipelineConfig):
    # Base dictionary from original script
    base_wells = {
        "Well-01": {"rate_blpd": 1000, "tubing_id_inch": 2.441, "depth_m": 2900, "thp_psi": 150, "wc": 40, "gor": 200},
        "Well-02": {"rate_blpd": 1372, "tubing_id_inch": 2.441, "depth_m": 2913, "thp_psi": 155, "wc": 37, "gor": 212},
        "Well-03": {"rate_blpd": 947,  "tubing_id_inch": 2.441, "depth_m": 3401, "thp_psi": 153, "wc": 43, "gor": 198},
        "Well-04": {"rate_blpd": 1650, "tubing_id_inch": 2.99,  "depth_m": 2871, "thp_psi": 143, "wc": 55, "gor": 175},
        "Well-05": {"rate_blpd": 1540, "tubing_id_inch": 2.99,  "depth_m": 2808, "thp_psi": 160, "wc": 35, "gor": 205}
    }
    
    custom_wells = {}
    for w in config.wells:
        if w in base_wells or w == "Uploaded_Well":
            w_data = base_wells[w].copy() if w in base_wells else base_wells["Well-01"].copy()
            w_data["tubing_id_inch"] = config.tubing_id_inch
            
            if config.thp_psi is not None:
                w_data["thp_psi"] = config.thp_psi
            if config.gor is not None:
                w_data["gor"] = config.gor
            if config.wc is not None:
                w_data["wc"] = config.wc
                
            custom_wells[w] = w_data
            
    env = os.environ.copy()
    env["WELLS_PARAMS"] = json.dumps(custom_wells)
    if config.upload_session_id:
        env["UPLOAD_SESSION_ID"] = config.upload_session_id
        env["UPLOAD_DIR"] = UPLOAD_DIR
    env["PYTHONUNBUFFERED"] = "1"
    
    async def log_generator():
        scripts = ["run_clean_dynamic_1_to_5.py", "data_prep_nn.py", "train_pinn.py", "validate_pinn.py"]
        
        for script in scripts:
            yield f"\n>>>> STARTING {script} <<<<\n".encode("utf-8")
            
            process = await asyncio.create_subprocess_exec(
                "python", script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"),
                env=env
            )
            
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                yield line
                
            await process.wait()
            if process.returncode != 0:
                yield f"\n>>>> ERROR IN {script} | EXIT CODE: {process.returncode} <<<<\n".encode("utf-8")
                break
            else:
                yield f"\n>>>> COMPLETED {script} <<<<\n".encode("utf-8")
                
        yield b"\n==== PIPELINE FULLY COMPLETED ====\n"
                
    return StreamingResponse(log_generator(), media_type="text/plain")

@app.get("/api/results")
async def get_results():
    # Return paths to the generated validation PNGs so the frontend can load them
    # Ensure cache busting by appending a timestamp
    import time
    ts = int(time.time())
    images = [f"/images/Dynamic_RMSE_Chart.png?t={ts}"]
    images += [f"/images/Well-0{i}_Dynamic_Proper_Results.png?t={ts}" for i in range(1, 6)]
    images += [f"/images/PINN_Val_Well-0{i}.png?t={ts}" for i in range(1, 6)]
    
    # Read computed metrics directly
    try:
        with open("metrics.json", "r") as f:
            metrics = json.load(f)
    except:
        metrics = {"mape": 0.0, "r2": 0.0}
        
    return {"images": images, "metrics": metrics}

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
