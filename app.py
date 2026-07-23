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
            df = pd.read_csv(file_path)
            
            # Simple check for required columns
            # Look for MD and Pressure
            columns = df.columns.tolist()
            md_col = next((c for c in columns if "MD" in c or "Depth" in c), None)
            press_col = next((c for c in columns if "Pressure" in c.lower()), None)
            
            if not md_col or not press_col:
                validation_results['csv'] = {
                    "status": "warning",
                    "filename": csv_file,
                    "error": "Could not identify MD or Pressure columns.",
                    "suggestion": "Ensure your CSV has columns that clearly state 'MD' (Measured Depth) and 'Pressure'."
                }
            else:
                validation_results['csv'] = {
                    "status": "valid",
                    "filename": csv_file,
                    "rows": len(df),
                    "columns": columns,
                    "preview": df.head(10).fillna("").to_dict(orient="records")
                }
                
                # Try to extract parameters from common "sidebar" metadata if it exists
                # Assuming the CSV has THP, GOR, WC somewhere, let's just make placeholders or try some simple parsing
                for idx, row in df.iterrows():
                    for col in columns:
                        val = str(row[col]).lower()
                        if 'thp' in val and 'psi' in val:
                            try:
                                extracted_params['thp_psi'] = float(row[columns[columns.index(col) + 1]])
                            except: pass
                        if 'gor' in val:
                            try:
                                extracted_params['gor'] = float(row[columns[columns.index(col) + 1]])
                            except: pass
                        if 'water cut' in val or 'wc' in val:
                            try:
                                extracted_params['wc'] = float(row[columns[columns.index(col) + 1]].replace('%',''))
                            except: pass
                            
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
            df = pd.read_csv(file_path)
            columns = df.columns.tolist()
            md_col = next((c for c in columns if "MD" in c or "Depth" in c), None)
            press_col = next((c for c in columns if "Pressure" in c.lower()), None)
            if md_col and press_col:
                # Clean NaNs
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
        if w in base_wells:
            w_data = base_wells[w].copy()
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
