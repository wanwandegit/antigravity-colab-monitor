---
name: colab-monitor
description: Standalone Google Colab controller & monitor (NO VS Code required). Use whenever the user wants to run Python/shell/Jupyter Notebooks on Google Colab, upload/download files to Colab, install packages, create/restart/stop cloud GPU/CPU/TPU runtimes, check Compute Units balance/burn rate/renewal countdown, or open the interactive Colab Monitor dashboard.
---

# Colab Monitor (Standalone Direct Mode — No VS Code Required)

Use the `colab-monitor` MCP server tools directly for **all** Google Colab tasks. You do **NOT** need VS Code, `jupyter-agent-bridge`, or manual server creation:
- `colab-monitor` connects directly to Google Colab's backend API, Jupyter Kernel WebSocket, and Contents REST API using the user's saved Google OAuth token.
- Calling `run_colab_code`, `run_colab_shell`, `run_colab_notebook`, `install_colab_packages`, or `colab_upload_file` **automatically provisions a Colab runtime** if none is currently running (`auto_create=True` by default), or automatically reuses/adopts an existing active runtime.
- Kernel state (imports, variables, loaded models) **persists across consecutive calls** in the same session until `restart_colab_kernel` or `stop_colab_runtime` is called.

## Cost-Control Policy (Mandatory)

- Google Colab charges compute units by uptime even when completely idle.
- For one-shot scripts/notebooks, pass `auto_stop=True` on `run_colab_code` / `run_colab_shell` / `run_colab_notebook` so the VM is released automatically on exit.
- For multi-step sessions, once the task finishes (and any needed outputs/plots/weights have been downloaded via `colab_download_file` or saved to Google Drive), **proactively call `stop_colab_runtime`** unless the user explicitly asks to keep the server running.
- After shutdown, confirm the runtime is released and report the updated Compute Units balance and burn rate (`0.00/hr`).

## Tools

### Monitoring & Dashboard
- `open_colab_monitor`: Opens the interactive **Colab Monitor** dashboard & built-in direct code console (side pane & sidebar).
- `get_colab_status(refresh_pricing=False, check_update=False, account="", all_accounts=False)`: Returns live Compute Units balance, hourly burn rate, eligible GPUs/TPUs, per-model billing rates (live-calibrated + auto-refreshed reference), monthly renewal countdown & 90-day FIFO expiring units, and active cloud runtimes. Pass `refresh_pricing=True` to force-sync the latest remote billing catalog, `check_update=True` to check GitHub for plugin updates, `account="<email or label>"` to inspect a specific connected account, or `all_accounts=True` to check balances and forgotten active runtimes across all connected accounts at once. (All execution, runtime, file, and billing tools also accept an optional `account` parameter to target a non-active connected account by email or label.)
- `set_billing_day(day_of_month, monthly_grant_units=0)`: Persists the monthly compute-unit grant day (`1–31`, or `0` to clear) and optional monthly grant quota (`100` / `200` / `500` CU).

### Direct Execution (No VS Code Needed)
- `run_colab_code(code="", file_path="", session="", accelerator="", high_mem=False, auto_create=True, auto_stop=False, timeout=180, save_images_dir="", env=None)`: Runs Python/IPython code (inline string or local `.py` file) directly on Colab. Supports `!shell` / `%%bash` magics and automatically saves matplotlib plots to local files.
- `run_colab_shell(command, session="", accelerator="", high_mem=False, auto_create=True, auto_stop=False, timeout=180, cwd="")`: Runs a bash command directly on the Colab VM with clean exit code, stdout, and stderr.
- `run_colab_notebook(notebook_path, session="", accelerator="", high_mem=False, auto_create=True, auto_stop=False, in_place=True, output_path="", cell_indices=None, stop_on_error=True, timeout=300, save_images_dir="")`: Executes a local `.ipynb` notebook cell-by-cell on Colab and writes outputs back to the `.ipynb` file.
- `install_colab_packages(packages, requirements_file="", session="", accelerator="", high_mem=False, auto_create=True, timeout=300)`: Installs Python packages on the Colab VM (prefers `uv`, falls back to `pip`).

### Direct File Transfer & Google Drive (No VS Code Needed)
- `mount_colab_drive(action="start", session="", job_id="", mount_path="/content/drive", account="")`: Mounts Google Drive on an active Colab VM using Google's official `credentials-propagation` flow (never run raw `drive.mount()` via `run_colab_code`, which hangs waiting for credentials). Call `action="start"` first; if it returns `status="awaiting_auth"` with `auth_url` and `job_id`, share the `auth_url` with the user to click Allow for their matching Google account, and once they confirm, call `mount_colab_drive(action="confirm", job_id="<job_id>")` to complete mounting `/content/drive/MyDrive`.
- `colab_list_files(path="/content", session="")`: Lists files and directories on the Colab VM.
- `colab_upload_file(local_path, remote_path="", session="", accelerator="", high_mem=False, auto_create=True)`: Uploads a local file OR entire local folder (auto-zipped & extracted) to Colab.
- `colab_download_file(remote_path, local_path, session="")`: Downloads a remote file OR remote folder from Colab to local disk.
- `colab_delete_file(remote_path, session="")`: Removes a remote file on Colab.

### Runtime & Kernel Lifecycle
- `create_colab_runtime(accelerator="CPU", name="", high_mem=False, init_kernel=True, work_dir="", packages=None, env=None, startup_code="")`: Explicitly provisions a new Colab cloud server (`CPU`, `T4`, `L4`, `G4`, `A100`, `H100`, `V5E1`, `V6E1`), warms up its kernel, applies optional startup config (working directory, pip packages, env vars, startup snippet), and auto-probes real GPU VRAM / RAM / CPU / Disk specs.
- `inspect_colab_runtime(session="")`: Probes live GPU model, VRAM used/total, GPU utilization/temp, RAM used/total, vCPU count, `/content` disk usage, and Python / CUDA / PyTorch versions on an active VM.
- `restart_colab_kernel(session="")`: Restarts the remote Python kernel (clears RAM/VRAM) without releasing the VM.
- `stop_colab_runtime(endpoint_or_name)`: Stops and releases an active Colab server by endpoint ID or session name.
- `get_colab_web_url(session="")`: Returns a browser URL that attaches Google Colab's web UI to the existing running VM without creating a duplicate instance.
