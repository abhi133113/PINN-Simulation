import os
import sys
import json
import subprocess
import glob
import streamlit as st
import numpy as np
import pandas as pd

# ─── Page Config ───
st.set_page_config(
    page_title="PINN Wellbore Simulation",
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ─── Custom CSS for premium dark theme ───
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    
    .main-header {
        background: linear-gradient(135deg, #0f0c29 0%, #302b63 50%, #24243e 100%);
        padding: 2rem 2.5rem;
        border-radius: 16px;
        margin-bottom: 2rem;
        border: 1px solid rgba(255,255,255,0.08);
    }
    .main-header h1 { color: #fff; margin: 0; font-size: 2rem; }
    .main-header p { color: rgba(255,255,255,0.7); margin: 0.3rem 0 0 0; font-size: 1rem; }
    
    .metric-card {
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
        border: 1px solid rgba(99, 102, 241, 0.3);
        border-radius: 12px;
        padding: 1.5rem;
        text-align: center;
    }
    .metric-card h3 { color: rgba(255,255,255,0.6); font-size: 0.85rem; margin: 0 0 0.5rem 0; text-transform: uppercase; letter-spacing: 1px; }
    .metric-card .value { color: #818cf8; font-size: 2.2rem; font-weight: 700; margin: 0; }
    .metric-card .unit { color: rgba(255,255,255,0.4); font-size: 0.85rem; }
    
    .status-pass { color: #34d399; font-weight: 600; }
    .status-fail { color: #f87171; font-weight: 600; }
    
    div[data-testid="stExpander"] { border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; }
</style>
""", unsafe_allow_html=True)

# ─── Header ───
st.markdown("""
<div class="main-header">
    <h1>🔬 PINN Network Pipeline Control</h1>
    <p>Configure and execute the Physics-Informed Neural Network simulation pipeline</p>
</div>
""", unsafe_allow_html=True)

# ─── Sidebar: Parameters ───
st.sidebar.markdown("## ⚙️ Pipeline Parameters")
tubing_diameter = st.sidebar.number_input("Tubing Diameter (inches)", min_value=0.5, max_value=10.0, value=2.99, step=0.01)
thp_psi = st.sidebar.number_input("THP — Tubing Head Pressure (psi)", min_value=0, max_value=5000, value=150, step=1)
gor = st.sidebar.number_input("GOR — Gas-Oil Ratio (scf/stb)", min_value=0, max_value=5000, value=200, step=1)
wc = st.sidebar.number_input("Water Cut (%)", min_value=0, max_value=100, value=40, step=1)

st.sidebar.markdown("---")
run_button = st.sidebar.button("🚀  Execute Training Pipeline", use_container_width=True)

# ─── Helper: Build wells config ───
def build_wells_config():
    base_wells = {
        "Well-01": {"rate_blpd": 1000, "tubing_id_inch": 2.441, "depth_m": 2900, "thp_psi": 150, "wc": 40, "gor": 200},
        "Well-02": {"rate_blpd": 1372, "tubing_id_inch": 2.441, "depth_m": 2913, "thp_psi": 155, "wc": 37, "gor": 212},
        "Well-03": {"rate_blpd": 947,  "tubing_id_inch": 2.441, "depth_m": 3401, "thp_psi": 153, "wc": 43, "gor": 198},
        "Well-04": {"rate_blpd": 1650, "tubing_id_inch": 2.99,  "depth_m": 2871, "thp_psi": 143, "wc": 55, "gor": 175},
        "Well-05": {"rate_blpd": 1540, "tubing_id_inch": 2.99,  "depth_m": 2808, "thp_psi": 160, "wc": 35, "gor": 205}
    }
    for w in base_wells:
        base_wells[w]["tubing_id_inch"] = tubing_diameter
        base_wells[w]["thp_psi"] = thp_psi
        base_wells[w]["gor"] = gor
        base_wells[w]["wc"] = wc
    return base_wells

# ─── Pipeline execution ───
if run_button:
    wells_config = build_wells_config()
    env = os.environ.copy()
    env["WELLS_PARAMS"] = json.dumps(wells_config)
    env["PYTHONUNBUFFERED"] = "1"
    
    scripts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")
    scripts = ["data_prep_nn.py", "train_pinn.py", "validate_pinn.py"]
    
    terminal_placeholder = st.empty()
    progress_bar = st.progress(0, text="Initializing pipeline...")
    full_log = ""
    
    for i, script in enumerate(scripts):
        progress_bar.progress((i) / len(scripts), text=f"Running {script}...")
        full_log += f"\n>>>> STARTING {script} <<<<\n"
        terminal_placeholder.code(full_log, language="bash")
        
        result = subprocess.run(
            [sys.executable, script],
            capture_output=True, text=True,
            cwd=scripts_dir, env=env
        )
        
        full_log += result.stdout
        if result.stderr:
            full_log += result.stderr
        terminal_placeholder.code(full_log, language="bash")
        
        if result.returncode != 0:
            full_log += f"\n>>>> ERROR IN {script} | EXIT CODE: {result.returncode} <<<<\n"
            terminal_placeholder.code(full_log, language="bash")
            progress_bar.progress(1.0, text=f"❌ Pipeline failed at {script}")
            st.error(f"Pipeline failed at `{script}`. Check the terminal log above for details.")
            st.stop()
        else:
            full_log += f"\n>>>> COMPLETED {script} <<<<\n"
            terminal_placeholder.code(full_log, language="bash")
    
    progress_bar.progress(1.0, text="✅ Pipeline fully completed!")
    full_log += "\n==== PIPELINE FULLY COMPLETED ====\n"
    terminal_placeholder.code(full_log, language="bash")
    st.success("Pipeline execution completed successfully!")
    st.rerun()

# ─── Results Dashboard ───
base_dir = os.path.dirname(os.path.abspath(__file__))
data_csv = os.path.join(base_dir, "PINN_Training_Data.csv")
weights_file = os.path.join(base_dir, "PINN_Weights_v1.pth")
val_images = sorted(glob.glob(os.path.join(base_dir, "PINN_Val_*.png")))

if os.path.exists(data_csv) and os.path.exists(weights_file) and len(val_images) > 0:
    st.markdown("---")
    st.markdown("## 📊 Validation Results Dashboard")
    
    # Compute global metrics from the data
    df = pd.read_csv(data_csv)
    
    # Load model and predict
    try:
        import torch
        sys.path.insert(0, os.path.join(base_dir, "scripts"))
        from train_pinn import PINN
        
        input_cols = [
            'TVD_m', 'Tubing_ID_in', 'Roughness_m', 'Deviation_deg',
            'THP_psi', 'Liquid_Rate_bpd', 'Water_Cut_pct', 'GOR_scf_stb',
            'Base_Oil_Density_kgm3', 'Base_Gas_Density_kgm3', 'Oil_Viscosity_cp',
            'Gas_Viscosity_cp', 'Bubble_Point_psig', 'Rs_scf_stb', 'Bo_rb_stb', 'Bg_ft3_scf'
        ]
        target_cols = ['Target_Pressure_psia', 'Target_Liquid_Holdup', 'Target_Mixture_Density_kgm3']
        
        X = df[input_cols].values
        Y_true = df[target_cols].values
        
        np.random.seed(42)
        indices = np.random.permutation(len(X))
        split = int(0.8 * len(X))
        train_idx = indices[:split]
        
        x_mean = X[train_idx].mean(axis=0)
        x_std = X[train_idx].std(axis=0) + 1e-8
        y_mean = Y_true[train_idx].mean(axis=0)
        y_std = Y_true[train_idx].std(axis=0) + 1e-8
        
        X_scaled = (X - x_mean) / x_std
        xt_scaled = torch.FloatTensor(X_scaled)
        
        model = PINN(input_dim=len(input_cols), hidden_dim=128, output_dim=len(target_cols))
        model.load_state_dict(torch.load(weights_file, map_location="cpu"))
        model.eval()
        
        with torch.no_grad():
            preds_scaled = model(xt_scaled).numpy()
        
        Y_pred = preds_scaled * y_std + y_mean
        
        # Global R²
        ss_res = np.sum((Y_true[:, 0] - Y_pred[:, 0])**2)
        ss_tot = np.sum((Y_true[:, 0] - np.mean(Y_true[:, 0]))**2)
        r2 = 1 - (ss_res / ss_tot)
        
        # Global MAPE
        mape = np.mean(np.abs((Y_true[:, 0] - Y_pred[:, 0]) / Y_true[:, 0])) * 100
        
        # Status
        status = "PASS" if mape < 10 else "REVIEW"
        status_class = "status-pass" if mape < 10 else "status-fail"
        
        # ─── Metric Cards ───
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.markdown(f"""<div class="metric-card">
                <h3>Pressure R²</h3>
                <p class="value">{r2:.4f}</p>
                <p class="unit">coefficient of determination</p>
            </div>""", unsafe_allow_html=True)
        with col2:
            st.markdown(f"""<div class="metric-card">
                <h3>Pressure MAPE</h3>
                <p class="value">{mape:.2f}%</p>
                <p class="unit">mean absolute % error</p>
            </div>""", unsafe_allow_html=True)
        with col3:
            st.markdown(f"""<div class="metric-card">
                <h3>Wells Validated</h3>
                <p class="value">{len(val_images)}</p>
                <p class="unit">wells processed</p>
            </div>""", unsafe_allow_html=True)
        with col4:
            st.markdown(f"""<div class="metric-card">
                <h3>Status</h3>
                <p class="value {status_class}">{status}</p>
                <p class="unit">MAPE &lt; 10% threshold</p>
            </div>""", unsafe_allow_html=True)
    except Exception as e:
        st.warning(f"Could not compute live metrics: {e}")
    
    # ─── Validation Charts ───
    st.markdown("### 🔍 Per-Well Validation Charts")
    for img_path in val_images:
        well_name = os.path.basename(img_path).replace("PINN_Val_", "").replace(".png", "")
        with st.expander(f"📈  {well_name}", expanded=True):
            st.image(img_path, use_container_width=True)

    # ─── Loss History ───
    loss_csv = os.path.join(base_dir, "PINN_Loss_History.csv")
    if os.path.exists(loss_csv):
        st.markdown("### 📉 Training Loss Convergence")
        loss_df = pd.read_csv(loss_csv)
        st.line_chart(loss_df.set_index("Epoch")["Loss"])

else:
    st.info("👆 Configure parameters in the sidebar and click **Execute Training Pipeline** to generate results.")
    st.markdown("""
    **Pipeline Steps:**
    1. `data_prep_nn.py` — Generate RK4 steady-state training data
    2. `train_pinn.py` — Train the Physics-Informed Neural Network
    3. `validate_pinn.py` — Validate PINN predictions against ground truth
    """)
