document.addEventListener("DOMContentLoaded", () => {
    // Pipeline elements
    const runBtn = document.getElementById("runPipelineBtn");
    const loader = document.getElementById("btnLoader");
    const terminal = document.getElementById("terminalOutput");
    const resultsSection = document.getElementById("resultsSection");
    const chartsGallery = document.getElementById("chartsGallery");
    
    // Parameter elements
    const tubingInput = document.getElementById("tubingDiameter");
    const thpInput = document.getElementById("thpInput");
    const gorInput = document.getElementById("gorInput");
    const wcInput = document.getElementById("wcInput");
    const btnText = document.querySelector(".btn-text");

    // Progress Bar Elements
    const pipelineProgressContainer = document.getElementById("pipelineProgressContainer");
    const progressStatusText = document.getElementById("progressStatusText");
    const progressFillBar = document.getElementById("progressFillBar");

    // Upload & Validation elements
    const validateBtn = document.getElementById("validateBtn");
    const valLoader = document.getElementById("valLoader");
    const step2 = document.getElementById("step2");
    const valBadges = document.getElementById("valBadges");
    const guidancePanel = document.getElementById("format-guidance");
    const guidanceText = document.getElementById("guidance-text");
    const devTableOuter = document.getElementById("dev-table");
    const csvTableOuter = document.getElementById("csv-table");
    const devTableHead = devTableOuter.querySelector("thead");
    const devTableBody = devTableOuter.querySelector("tbody");
    const csvTableHead = csvTableOuter.querySelector("thead");
    const csvTableBody = csvTableOuter.querySelector("tbody");
    
    let currentSessionId = null;
    let selectedFiles = { dev: null, csv: null, pvt: null };
    let chartTvdInstance = null;
    let chartPressureInstance = null;

    // ----- UPLOAD LOGIC -----
    const zones = [
        { id: 'drop-dev', fileId: 'file-dev', typeKey: 'dev' },
        { id: 'drop-csv', fileId: 'file-csv', typeKey: 'csv' },
        { id: 'drop-pvt', fileId: 'file-pvt', typeKey: 'pvt' }
    ];

    zones.forEach(z => {
        const zoneEl = document.getElementById(z.id);
        const fileInput = document.getElementById(z.fileId);
        const statusEl = zoneEl.querySelector('.file-status');

        fileInput.addEventListener('change', (e) => {
            if (e.target.files.length > 0) {
                handleFileSelect(z.typeKey, e.target.files[0], statusEl);
            }
        });

        // Drag events
        zoneEl.addEventListener('dragover', (e) => {
            e.preventDefault();
            zoneEl.classList.add('dragover');
        });
        zoneEl.addEventListener('dragleave', () => {
            zoneEl.classList.remove('dragover');
        });
        zoneEl.addEventListener('drop', (e) => {
            e.preventDefault();
            zoneEl.classList.remove('dragover');
            if (e.dataTransfer.files.length > 0) {
                handleFileSelect(z.typeKey, e.dataTransfer.files[0], statusEl);
            }
        });
    });

    function handleFileSelect(typeKey, file, statusEl) {
        selectedFiles[typeKey] = file;
        statusEl.textContent = `Selected: ${file.name} (${(file.size/1024).toFixed(1)} KB)`;
        statusEl.className = 'file-status success';
        checkEnableValidate();
    }

    function checkEnableValidate() {
        if (selectedFiles.dev || selectedFiles.csv || selectedFiles.pvt) {
            validateBtn.disabled = false;
        }
    }

    // ----- VALIDATION & PREVIEW LOGIC -----
    validateBtn.addEventListener("click", async () => {
        validateBtn.disabled = true;
        valLoader.style.display = "inline-block";
        guidancePanel.style.display = "none";
        step2.classList.add("hidden");
        
        try {
            // 1. Upload files
            const formData = new FormData();
            if (selectedFiles.dev) formData.append("files", selectedFiles.dev);
            if (selectedFiles.csv) formData.append("files", selectedFiles.csv);
            if (selectedFiles.pvt) formData.append("files", selectedFiles.pvt);
            
            const uploadRes = await fetch("/api/upload", {
                method: "POST",
                body: formData
            });
            if (!uploadRes.ok) throw new Error("Upload failed");
            const uploadData = await uploadRes.json();
            currentSessionId = uploadData.session_id;

            // 2. Validate session
            const valRes = await fetch(`/api/validate/${currentSessionId}`);
            const valData = await valRes.json();
            
            // 3. Render Badges & Guidance
            renderValidation(valData.validation);
            
            // 4. Auto-fill parameters
            if (valData.extracted_params) {
                if (valData.extracted_params.thp_psi) thpInput.value = valData.extracted_params.thp_psi;
                if (valData.extracted_params.gor) gorInput.value = valData.extracted_params.gor;
                if (valData.extracted_params.wc) wcInput.value = valData.extracted_params.wc;
            }
            
            // 5. Fetch Preview Data for Charts
            const prevRes = await fetch(`/api/preview/${currentSessionId}`);
            const prevData = await prevRes.json();
            
            // 6. Render Charts
            renderCharts(prevData);
            
            step2.classList.remove("hidden");
            
        } catch (err) {
            alert("Error during validation: " + err.message);
        } finally {
            validateBtn.disabled = false;
            valLoader.style.display = "none";
        }
    });

    function renderValidation(validation) {
        valBadges.innerHTML = "";
        let issues = [];
        
        const types = [
            { key: 'dev', name: 'Deviation (.DEV)' },
            { key: 'csv', name: 'Sensor (.csv)' },
            { key: 'pvt', name: 'PVT (.xlsx)' }
        ];

        types.forEach(t => {
            if (validation[t.key]) {
                const val = validation[t.key];
                const badge = document.createElement("div");
                badge.className = `badge ${val.status}`;
                
                let icon = val.status === 'valid' ? '✅' : val.status === 'invalid' ? '❌' : val.status === 'warning' ? '⚠️' : '❓';
                badge.innerHTML = `${icon} ${t.name}: ${val.status.toUpperCase()}`;
                valBadges.appendChild(badge);
                
                if (val.status === 'invalid' || val.status === 'warning') {
                    issues.push(`<strong>${t.name}</strong>: ${val.suggestion || val.error}`);
                }
                
                // Render table preview if valid
                if (val.status === 'valid' && val.preview) {
                    if (t.key === 'dev') renderTable(devTableHead, devTableBody, val.columns, val.preview);
                    if (t.key === 'csv') renderTable(csvTableHead, csvTableBody, val.columns, val.preview);
                }
            }
        });
        
        if (issues.length > 0) {
            guidancePanel.style.display = "block";
            guidanceText.innerHTML = issues.join("<br><br>");
        }
    }

    function renderTable(thead, tbody, columns, rows) {
        thead.innerHTML = ""; tbody.innerHTML = "";
        const trHead = document.createElement("tr");
        columns.forEach(c => {
            const th = document.createElement("th");
            th.textContent = c;
            trHead.appendChild(th);
        });
        thead.appendChild(trHead);
        
        rows.forEach(r => {
            const tr = document.createElement("tr");
            columns.forEach(c => {
                const td = document.createElement("td");
                let val = r[c] !== undefined ? r[c] : "";
                if (typeof val === 'number') val = val.toFixed(2);
                td.textContent = val;
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
    }

    function renderCharts(data) {
        // MD vs TVD (Trajectory)
        if (chartTvdInstance) chartTvdInstance.destroy();
        const ctxTvd = document.getElementById('chart-tvd').getContext('2d');
        if (data.dev && data.dev.md && data.dev.md.length > 0) {
            chartTvdInstance = new Chart(ctxTvd, {
                type: 'line',
                data: {
                    labels: data.dev.md,
                    datasets: [{
                        label: 'Trajectory (MD vs TVD)',
                        data: data.dev.tvd,
                        borderColor: '#818cf8',
                        borderWidth: 2,
                        pointRadius: 0,
                        fill: true,
                        backgroundColor: 'rgba(129, 140, 248, 0.1)'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: true, labels: { color: '#cbd5e1' } } },
                    scales: {
                        x: { title: { display: true, text: 'Measured Depth (m)', color: '#94a3b8' }, ticks: { color: '#cbd5e1' } },
                        y: { title: { display: true, text: 'True Vertical Depth (m)', color: '#94a3b8' }, ticks: { color: '#cbd5e1' }, reverse: true }
                    }
                }
            });
        }
        
        // MD vs Pressure
        if (chartPressureInstance) chartPressureInstance.destroy();
        const ctxPress = document.getElementById('chart-pressure').getContext('2d');
        if (data.csv && data.csv.md && data.csv.md.length > 0) {
            chartPressureInstance = new Chart(ctxPress, {
                type: 'scatter',
                data: {
                    datasets: [{
                        label: 'Sensor Pressure (psi)',
                        data: data.csv.md.map((m, i) => ({ x: m, y: data.csv.pressure[i] })),
                        backgroundColor: '#f472b6',
                        borderColor: '#ec4899',
                        pointRadius: 3
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: true, labels: { color: '#cbd5e1' } } },
                    scales: {
                        x: { title: { display: true, text: 'Measured Depth (m)', color: '#94a3b8' }, ticks: { color: '#cbd5e1' } },
                        y: { title: { display: true, text: 'Pressure (psi)', color: '#94a3b8' }, ticks: { color: '#cbd5e1' } }
                    }
                }
            });
        }
    }


    // ----- EXECUTION LOGIC -----
    runBtn.addEventListener("click", async () => {
        // UI reset
        runBtn.disabled = true;
        loader.style.display = "block";
        btnText.innerText = "Executing Pipeline...";
        terminal.innerHTML = "";
        resultsSection.classList.add("hidden");
        chartsGallery.innerHTML = "";
        
        // Reset and Reveal Progress
        pipelineProgressContainer.classList.remove("hidden");
        progressFillBar.style.width = "5%";
        progressFillBar.classList.remove("error");
        progressStatusText.classList.remove("error");
        progressStatusText.innerText = "Initializing Pipeline Environment...";
        
        const tDiameter = parseFloat(tubingInput.value);
        const pThp = parseFloat(thpInput.value);
        const pGor = parseFloat(gorInput.value);
        const pWc = parseFloat(wcInput.value);

        try {
            // Initiate the SSE/Streaming response
            const payload = { 
                tubing_id_inch: tDiameter,
                thp_psi: pThp,
                gor: pGor,
                wc: pWc
            };
            if (currentSessionId) {
                payload.upload_session_id = currentSessionId;
                payload.wells = ["Uploaded_Well"]; // Mock single well for upload session
            }

            const response = await fetch("/api/run", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            if (!response.body) throw new Error("ReadableStream not supported in this browser.");
            
            const reader = response.body.getReader();
            const decoder = new TextDecoder("utf-8");

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                
                const chunk = decoder.decode(value, { stream: true });
                terminal.appendChild(document.createTextNode(chunk));
                terminal.scrollTop = terminal.scrollHeight; // auto-scroll
                
                // Track progress from SSE stream markers
                if (chunk.includes("run_clean_dynamic")) {
                    progressFillBar.style.width = "25%";
                    progressStatusText.innerText = "Executing RK4 Steady State Solver...";
                } else if (chunk.includes("data_prep_nn")) {
                    progressFillBar.style.width = "50%";
                    progressStatusText.innerText = "Preparing Physics-Consistent Tensors...";
                } else if (chunk.includes("train_pinn")) {
                    progressFillBar.style.width = "75%";
                    progressStatusText.innerText = "Training PINN Neural Network...";
                } else if (chunk.includes("validate_pinn")) {
                    progressFillBar.style.width = "90%";
                    progressStatusText.innerText = "Running Validation Benchmarks...";
                } else if (chunk.includes("ERROR IN")) {
                    progressFillBar.classList.add("error");
                    progressStatusText.classList.add("error");
                    progressStatusText.innerText = "Pipeline Execution Failed!";
                } else if (chunk.includes("PIPELINE FULLY COMPLETED")) {
                    progressFillBar.style.width = "100%";
                    progressStatusText.innerText = "Pipeline Complete. Fetching Results...";
                }
            }

            // Pipeline finished, fetch results
            fetchResults();

        } catch (error) {
            terminal.innerHTML += `\nError: ${error.message}\n`;
            progressFillBar.classList.add("error");
            progressStatusText.classList.add("error");
            progressStatusText.innerText = "Network Error Occurred!";
        } finally {
            runBtn.disabled = false;
            loader.style.display = "none";
            btnText.innerText = "Execute Training Pipeline";
        }
    });

    async function fetchResults() {
        try {
            const res = await fetch("/api/results");
            const data = await res.json();
            
            if (data.metrics) {
                document.getElementById('mapeScore').innerText = data.metrics.mape.toFixed(2) + '%';
                document.getElementById('r2Score').innerText = (data.metrics.r2 || 0).toFixed(4);
            }
            
            if (data.images && data.images.length > 0) {
                resultsSection.classList.remove("hidden");
                // Reveal with small stagger animation
                data.images.forEach((imgUrl, idx) => {
                    setTimeout(() => {
                        const card = document.createElement("div");
                        card.className = "chart-card";
                        card.style.opacity = 0;
                        card.style.transform = "translateY(20px)";
                        card.style.transition = "all 0.5s ease";
                        
                        card.innerHTML = `<img src="${imgUrl}" alt="Validation Chart">`;
                        chartsGallery.appendChild(card);
                        
                        // force repaint
                        requestAnimationFrame(() => {
                            card.style.opacity = 1;
                            card.style.transform = "translateY(0)";
                        });
                    }, idx * 150); // stagger
                });
            }
        } catch (e) {
            console.error("Failed to load results", e);
        }
    }
});
