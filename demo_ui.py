from flask import Flask, request, jsonify, render_template_string
import json
import os
import time
import sys
import platform
import subprocess
import requests

# ============================================================
# DEMO UI AJAX VERSION - MYSQL STORAGE - NO PAGE RELOAD
#
# Cách chạy:
#   1) python generate_data.py
#   2) python directory_server.py
#   3) python regional_node.py NA 5001
#   4) python regional_node.py EU 5002
#   5) python regional_node.py ASIA 5003
#   6) python demo_ui.py
#   7) Mở: http://127.0.0.1:8000
#
# Lưu ý để nút Kill hoạt động ổn định:
#   - Nên sửa regional_node.py:
#       app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DIRECTORY_URL = "http://127.0.0.1:5000"
SITE_URLS = {
    "NA": "http://127.0.0.1:5001",
    "EU": "http://127.0.0.1:5002",
    "ASIA": "http://127.0.0.1:5003",
}
REGIONS = ["NA", "EU", "ASIA"]
NODE_PORTS = {"NA": 5001, "EU": 5002, "ASIA": 5003}

STARTED_PROCESSES = {}
app = Flask(__name__)


# ========================= PROCESS HELPERS =========================

def is_windows():
    return platform.system().lower().startswith("windows")


def run_silent(cmd):
    kwargs = {
        "capture_output": True,
        "text": True,
        "check": False,
    }
    if is_windows() and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def get_pids_by_port(port):
    """Return PIDs listening on a port."""
    pids = set()

    if is_windows():
        result = run_silent(["netstat", "-ano"])
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5:
                local_address = parts[1]
                state = parts[3]
                pid = parts[-1]
                if local_address.endswith(f":{port}") and state.upper() == "LISTENING" and pid.isdigit():
                    pids.add(int(pid))
    else:
        result = run_silent(["lsof", "-ti", f":{port}"])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                pids.add(int(line.strip()))

    return sorted(pids)


def get_windows_process_info(pid):
    """
    Return (parent_pid, command_line) for a Windows process.
    Used to kill Flask debug reloader parent safely.
    """
    if not is_windows():
        return None, ""

    try:
        ps_command = (
            f"$p = Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\"; "
            "$p | Select-Object -Property ParentProcessId,CommandLine | ConvertTo-Json -Compress"
        )
        result = run_silent(["powershell", "-NoProfile", "-Command", ps_command])
        if result.returncode != 0 or not result.stdout.strip():
            return None, ""

        data = json.loads(result.stdout)
        parent_pid = data.get("ParentProcessId")
        command_line = data.get("CommandLine") or ""
        return int(parent_pid) if parent_pid is not None else None, command_line
    except Exception:
        return None, ""


def kill_pid_tree(pid):
    """Kill a PID and its child processes."""
    if is_windows():
        # /T kills child processes; /F forces termination.
        result = run_silent(["taskkill", "/PID", str(pid), "/F", "/T"])
        return result.returncode == 0, (result.stdout + result.stderr).strip()
    else:
        result = run_silent(["kill", "-9", str(pid)])
        return result.returncode == 0, (result.stdout + result.stderr).strip()


def kill_node_process(region):
    """
    Kill a regional node by port.
    Handles normal Flask process and Flask debug reloader process.
    """
    region = region.upper()
    if region not in NODE_PORTS:
        return False, f"Invalid region: {region}"

    port = NODE_PORTS[region]
    listening_pids = get_pids_by_port(port)

    if not listening_pids:
        return False, f"Node {region} is not running on port {port}."

    pids_to_kill = set(listening_pids)

    # If regional_node.py was started with Flask debug=True,
    # the listening child may be restarted by a parent reloader.
    # Kill parent only when it is also a regional_node.py process.
    if is_windows():
        for pid in listening_pids:
            parent_pid, _cmd = get_windows_process_info(pid)
            if parent_pid:
                _grand, parent_cmd = get_windows_process_info(parent_pid)
                if "regional_node.py" in parent_cmd:
                    pids_to_kill.add(parent_pid)

    killed = []
    errors = []

    # Kill parents first when present, then children.
    for pid in sorted(pids_to_kill, reverse=True):
        ok, msg = kill_pid_tree(pid)
        if ok:
            killed.append(pid)
        else:
            errors.append(f"PID {pid}: {msg}")

    time.sleep(1)

    still_running = get_pids_by_port(port)
    if still_running:
        return False, (
            f"Tried to kill Node {region}, but port {port} is still running. "
            f"Remaining PID(s): {still_running}. "
            "Hãy sửa regional_node.py thành debug=False, use_reloader=False rồi chạy lại."
        )

    if killed:
        return True, f"Killed Node {region} on port {port}. PID(s): {killed}"

    return False, "; ".join(errors) if errors else f"Could not kill Node {region}."


def start_node_process(region):
    region = region.upper()
    if region not in NODE_PORTS:
        return False, f"Invalid region: {region}"

    port = NODE_PORTS[region]
    existing = get_pids_by_port(port)
    if existing:
        return True, f"Node {region} is already running on port {port}. PID(s): {existing}"

    script_path = os.path.join(BASE_DIR, "regional_node.py")
    if not os.path.exists(script_path):
        return False, f"regional_node.py not found at: {script_path}"

    try:
        if is_windows():
            proc = subprocess.Popen(
                [sys.executable, script_path, region, str(port)],
                cwd=BASE_DIR,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            proc = subprocess.Popen(
                [sys.executable, script_path, region, str(port)],
                cwd=BASE_DIR,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        STARTED_PROCESSES[region] = proc
        time.sleep(1.5)

        if get_pids_by_port(port):
            return True, f"Started Node {region} on port {port}. PID: {proc.pid}"
        return False, f"Tried to start Node {region}, but port {port} is still not listening."
    except Exception as exc:
        return False, f"Cannot start Node {region}: {exc}"


# ========================= DATA HELPERS =========================

def fetch_directory_from_server():
    """Lấy mapping OID -> Region từ Directory Server. Không đọc file JSON local nữa."""
    try:
        resp = requests.get(f"{DIRECTORY_URL}/all", timeout=3)
        if resp.status_code == 200:
            return resp.json().get("directory", {})
    except requests.exceptions.RequestException:
        pass

    return {}


# ========================= SYSTEM HELPERS =========================

def health_check():
    results = {}

    try:
        r = requests.get(f"{DIRECTORY_URL}/health", timeout=1.5)
        if r.status_code == 200:
            results["Directory"] = {"status": "alive", "detail": r.json()}
        else:
            results["Directory"] = {"status": "error", "detail": r.text}
    except requests.exceptions.RequestException as exc:
        results["Directory"] = {"status": "down", "detail": str(exc)}

    for region, url in SITE_URLS.items():
        try:
            r = requests.get(f"{url}/health", timeout=1.5)
            if r.status_code == 200:
                results[region] = {"status": "alive", "detail": r.json()}
            else:
                results[region] = {"status": "error", "detail": r.text}
        except requests.exceptions.RequestException as exc:
            results[region] = {"status": "down", "detail": str(exc)}

    return results


def lookup_oid(oid):
    try:
        resp = requests.get(f"{DIRECTORY_URL}/lookup/{oid}", timeout=2)
        if resp.status_code == 200:
            return resp.json().get("location"), None
        return None, f"Directory lookup failed: {resp.text}"
    except requests.exceptions.RequestException as exc:
        return None, f"Directory Server unavailable: {exc}"


def fetch_user(region, oid, retries=3):
    url = SITE_URLS.get(region)
    if not url:
        return None, f"Unknown region: {region}"

    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(f"{url}/user/{oid}", timeout=2)
            if resp.status_code == 200:
                return resp.json(), None
            return None, f"User not found in {region}: {resp.text}"
        except requests.exceptions.RequestException as exc:
            last_error = f"Attempt {attempt}/{retries}: cannot connect to {region}: {exc}"
            time.sleep(0.5)

    return None, last_error


def query_user_by_oid(oid):
    steps = [f"Client receives OID: {oid}"]

    region, error = lookup_oid(oid)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Directory mapping: {oid} -> {region}")

    user, error = fetch_user(region, oid, retries=3)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Regional Node {region} returned the User object.")
    return user, steps, None


def post_user(region, user):
    resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
    return resp.status_code == 201, resp.text


def delete_user(region, oid):
    try:
        requests.delete(f"{SITE_URLS[region]}/user/{oid}", timeout=3)
    except requests.exceptions.RequestException:
        pass


def move_user(oid, new_region):
    steps = [f"Move request: OID {oid} -> {new_region}"]

    if new_region not in SITE_URLS:
        return None, steps, f"Invalid target region: {new_region}"

    old_region, error = lookup_oid(oid)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Old location from Directory: {old_region}")

    if old_region == new_region:
        steps.append("User is already in the target region. Please choose another region to demonstrate migration.")
        user, _, _ = query_user_by_oid(oid)
        return user, steps, "Target region is the same as current region."

    user, error = fetch_user(old_region, oid, retries=3)
    if error:
        steps.append(f"ERROR: Cannot fetch old object: {error}")
        return None, steps, error

    steps.append(f"Fetched User object from Node {old_region}")

    moved_user = dict(user)
    moved_user["oid"] = oid
    moved_user["region"] = new_region

    try:
        ok, msg = post_user(new_region, moved_user)
        if not ok:
            steps.append(f"ERROR: Cannot insert object into Node {new_region}: {msg}")
            return None, steps, f"Cannot insert object into Node {new_region}: {msg}"

        steps.append(f"Inserted same OID into Node {new_region}")

        update_resp = requests.put(
            f"{DIRECTORY_URL}/update",
            json={"oid": oid, "new_region": new_region, "expected_old_region": old_region},
            timeout=3,
        )

        if update_resp.status_code != 200:
            delete_user(new_region, oid)
            steps.append("Directory update failed. Rolled back the new copy.")
            return None, steps, f"Directory update failed: {update_resp.text}"

        steps.append(f"Updated Directory: {oid} -> {new_region}")

        delete_user(old_region, oid)
        steps.append(f"Deleted old copy from Node {old_region}")
        steps.append("Move completed. OID is unchanged.")

        user_after, _, _ = query_user_by_oid(oid)
        return user_after, steps, None

    except requests.exceptions.RequestException as exc:
        steps.append(f"ERROR: Move failed: {exc}")
        return None, steps, str(exc)



def create_user_object_manually(oid, username, bio, region, interests_text):
    steps = [f"Create request received for OID: {oid}"]

    oid = (oid or "").strip()
    username = (username or "").strip()
    bio = (bio or "").strip()
    region = (region or "").strip().upper()
    interests_text = interests_text or ""

    if not oid:
        return None, steps, "OID is required."

    if not username:
        return None, steps, "Username is required."

    if region not in SITE_URLS:
        return None, steps, f"Invalid region: {region}. Must be one of {REGIONS}."

    # 1. Check duplicate OID in Directory first.
    try:
        lookup_resp = requests.get(f"{DIRECTORY_URL}/lookup/{oid}", timeout=2)
        if lookup_resp.status_code == 200:
            current_region = lookup_resp.json().get("location", "UNKNOWN")
            error = f"Duplicate OID: {oid} already exists in Directory at region {current_region}."
            steps.append(f"ERROR: {error}")
            return None, steps, error

        if lookup_resp.status_code != 404:
            error = f"Cannot verify duplicate OID. Directory response: {lookup_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append("Directory check passed: OID does not exist.")
    except requests.exceptions.RequestException as exc:
        error = f"Directory Server unavailable while checking duplicate OID: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error

    interests = [
        item.strip()
        for item in interests_text.split(",")
        if item.strip()
    ]

    user = {
        "oid": oid,
        "username": username,
        "bio": bio,
        "region": region,
        "interests": interests,
    }

    # 2. Extra safety: check duplicate object inside target Regional Node.
    try:
        node_check_resp = requests.get(f"{SITE_URLS[region]}/user/{oid}", timeout=2)
        if node_check_resp.status_code == 200:
            error = f"Duplicate OID: {oid} already exists in Regional Node {region}."
            steps.append(f"ERROR: {error}")
            return None, steps, error
    except requests.exceptions.RequestException:
        # If the target node is down, the POST step below will report a clearer error.
        pass

    # 3. Insert into Regional Node.
    try:
        create_resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
        if create_resp.status_code != 201:
            error = f"Cannot create user in Node {region}: {create_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append(f"Inserted User object into Regional Node {region}.")
    except requests.exceptions.RequestException as exc:
        error = f"Cannot connect to Regional Node {region}: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error

    # 4. Register OID in Directory Server.
    try:
        register_resp = requests.post(
            f"{DIRECTORY_URL}/register",
            json={"oid": oid, "region": region},
            timeout=3,
        )

        if register_resp.status_code not in (200, 201):
            # Rollback object if Directory registration fails.
            delete_user(region, oid)
            error = f"Directory registration failed. Rolled back user in Node {region}. Response: {register_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append(f"Registered Directory mapping: {oid} -> {region}.")
        steps.append("Create completed. New User object is now queryable by OID.")
        return user, steps, None
    except requests.exceptions.RequestException as exc:
        delete_user(region, oid)
        error = f"Directory Server unavailable during register. Rolled back user in Node {region}: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error


def get_ui_state():
    directory = fetch_directory_from_server()
    items = list(directory.items())
    return {
        "health": health_check(),
        "directory_items": items,
        "directory_preview": items[:10],
        "directory_count": len(directory),
        "directory_file": "MySQL table: directory",
    }


# ========================= HTML =========================

HTML = """
<!doctype html>
<html lang="vi">
<head>
    <meta charset="utf-8">
    <title>Distributed Social Media Profiles - Demo UI</title>
    <style>
        body { margin: 0; font-family: Arial, sans-serif; background: #f3f6fb; color: #172033; }
        header { background: #172033; color: white; padding: 22px 36px; }
        header h1 { margin: 0 0 6px 0; font-size: 28px; }
        header p { margin: 0; opacity: 0.9; font-size: 16px; }
        main { max-width: 1180px; margin: 24px auto; padding: 0 20px; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
        .card { background: white; border-radius: 14px; padding: 20px; box-shadow: 0 6px 18px rgba(0,0,0,0.08); margin-bottom: 18px; }
        .card h2 { margin: 0 0 14px 0; font-size: 20px; color: #172033; }
        label { display: block; font-weight: bold; margin: 10px 0 6px; }
        select, input { width: 100%; padding: 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; box-sizing: border-box; }
        .oid-tools { display: grid; grid-template-columns: 1fr; gap: 10px; }
        .field-hint { font-size: 13px; color: #475569; margin-top: 4px; line-height: 1.35; }
        .manual-oid-row { display: grid; grid-template-columns: 1fr auto; gap: 8px; align-items: end; }
        .manual-oid-row button { margin-top: 0; white-space: nowrap; }
        @media (max-width: 760px) { .manual-oid-row { grid-template-columns: 1fr; } }
        button, .button-link { margin-top: 12px; padding: 10px 14px; background: #2563eb; color: white; border: none; border-radius: 8px; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-block; }
        button:hover, .button-link:hover { background: #1d4ed8; }
        button:disabled { background: #94a3b8; cursor: not-allowed; }
        .status-row { display: flex; justify-content: space-between; border-bottom: 1px solid #e5e7eb; padding: 10px 0; }
        .badge { padding: 4px 10px; border-radius: 999px; font-weight: bold; font-size: 12px; }
        .alive { background: #dcfce7; color: #166534; }
        .down { background: #fee2e2; color: #991b1b; }
        .error { background: #fef3c7; color: #92400e; }
        pre { background: #0f172a; color: #e5e7eb; padding: 14px; border-radius: 10px; overflow-x: auto; white-space: pre-wrap; }
        .steps { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; }
        .steps li { margin: 6px 0; }
        table { width: 100%; border-collapse: collapse; font-size: 14px; }
        th, td { text-align: left; padding: 10px; border-bottom: 1px solid #e5e7eb; }
        th { background: #f8fafc; }
        .note { background: #eff6ff; border-left: 4px solid #2563eb; padding: 12px; border-radius: 8px; line-height: 1.45; }
        .warning-note { background: #fff7ed; border-left: 4px solid #f97316; }
        .full { grid-column: 1 / -1; }
        .small { font-size: 13px; color: #475569; }
        .hidden { display: none; }
        #result-area { scroll-margin-top: 24px; }
    </style>

    <script>
        function escapeHtml(value) {
            return String(value)
                .replaceAll("&", "&amp;")
                .replaceAll("<", "&lt;")
                .replaceAll(">", "&gt;")
                .replaceAll('"', "&quot;")
                .replaceAll("'", "&#039;");
        }

        function setBusy(button, busyText) {
            if (!button) return;
            button.dataset.originalText = button.textContent;
            button.textContent = busyText;
            button.disabled = true;
        }

        function clearBusy(button) {
            if (!button) return;
            button.textContent = button.dataset.originalText || button.textContent;
            button.disabled = false;
        }

        function generateUuidValue() {
            if (window.crypto && window.crypto.randomUUID) {
                return window.crypto.randomUUID();
            }

            return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function(c) {
                const r = Math.random() * 16 | 0;
                const v = c === "x" ? r : (r & 0x3 | 0x8);
                return v.toString(16);
            });
        }

        function renderHealth(health) {
            const box = document.getElementById("health-box");
            box.innerHTML = "";

            for (const [name, info] of Object.entries(health)) {
                const row = document.createElement("div");
                row.className = "status-row";
                row.innerHTML = `
                    <span><strong>${escapeHtml(name)}</strong></span>
                    <span class="badge ${escapeHtml(info.status)}">${escapeHtml(info.status).toUpperCase()}</span>
                `;
                box.appendChild(row);
            }
        }

        function renderDirectory(state) {
            const previewBody = document.getElementById("directory-preview-body");
            const count = document.getElementById("directory-count");
            const file = document.getElementById("directory-file");
            const emptyWarning = document.getElementById("directory-empty-warning");

            previewBody.innerHTML = "";
            for (const [oid, region] of state.directory_preview) {
                const tr = document.createElement("tr");
                tr.innerHTML = `<td>${escapeHtml(oid)}</td><td><strong>${escapeHtml(region)}</strong></td>`;
                previewBody.appendChild(tr);
            }

            count.textContent = state.directory_count;
            file.textContent = state.directory_file;
            emptyWarning.classList.toggle("hidden", state.directory_count !== 0);
            renderOidSelects(state.directory_items);
        }

        let directoryItemsCache = [];
        let oidRegionMap = new Map();

        function getRegionForOid(oid) {
            return oidRegionMap.get((oid || "").trim()) || "";
        }

        function getChosenOid(selectId, inputId) {
            const input = document.getElementById(inputId);
            const select = document.getElementById(selectId);
            const typedOid = input ? input.value.trim() : "";
            const selectedOid = select ? select.value.trim() : "";
            return typedOid || selectedOid;
        }

        function fillManualOidFromSelect(selectId, inputId) {
            const select = document.getElementById(selectId);
            const input = document.getElementById(inputId);
            if (!select || !input) return;
            input.value = select.value || "";
        }

        function syncSelectFromInput(selectId, inputId) {
            const select = document.getElementById(selectId);
            const input = document.getElementById(inputId);
            if (!select || !input) return;
            const typedOid = input.value.trim();
            const exact = [...select.options].find(o => o.value === typedOid);
            if (exact) select.value = typedOid;
        }

        function syncHiddenOid(selectId, inputId, hiddenId) {
            const hidden = document.getElementById(hiddenId);
            if (!hidden) return "";
            const oid = getChosenOid(selectId, inputId);
            hidden.value = oid;
            return oid;
        }

        function renderOidSelects(items) {
            directoryItemsCache = items || [];
            oidRegionMap = new Map(directoryItemsCache.map(([oid, region]) => [oid, region]));

            const querySelect = document.getElementById("query-oid-select");
            const moveSelect = document.getElementById("move-oid-select");
            const queryInput = document.getElementById("query-oid-input");
            const moveInput = document.getElementById("move-oid-input");
            const queryList = document.getElementById("query-oid-suggestions");
            const moveList = document.getElementById("move-oid-suggestions");

            const oldQuery = getChosenOid("query-oid-select", "query-oid-input");
            const oldMove = getChosenOid("move-oid-select", "move-oid-input");

            querySelect.innerHTML = "";
            moveSelect.innerHTML = "";
            queryList.innerHTML = "";
            moveList.innerHTML = "";

            for (const [oid, region] of directoryItemsCache) {
                const displayText = `${oid} - ${region}`;

                const opt1 = document.createElement("option");
                opt1.value = oid;
                opt1.dataset.region = region;
                // Query section must show only OID, not the region.
                // The region is still kept internally in data-region for lookup logic.
                opt1.textContent = oid;
                querySelect.appendChild(opt1);

                const opt2 = document.createElement("option");
                opt2.value = oid;
                opt2.dataset.region = region;
                opt2.textContent = displayText;
                moveSelect.appendChild(opt2);

                const suggest1 = document.createElement("option");
                // Query suggestions show only OID. Do not show NA/EU/ASIA here.
                suggest1.value = oid;
                queryList.appendChild(suggest1);

                const suggest2 = document.createElement("option");
                suggest2.value = oid;
                suggest2.label = region;
                moveList.appendChild(suggest2);
            }

            const queryHasOld = [...querySelect.options].some(o => o.value === oldQuery);
            const moveHasOld = [...moveSelect.options].some(o => o.value === oldMove);

            if (queryHasOld) querySelect.value = oldQuery;
            if (moveHasOld) moveSelect.value = oldMove;

            // One visible combobox field: show the preserved OID if available,
            // otherwise show the first available OID so the UI does not look empty.
            if (queryInput) {
                queryInput.value = queryHasOld ? oldQuery : (querySelect.value || "");
            }
            if (moveInput) {
                moveInput.value = moveHasOld ? oldMove : (moveSelect.value || "");
            }

            syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
            syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
            updateMoveRegionInfo();

            const noDataMessages = document.querySelectorAll(".no-data-message");
            for (const message of noDataMessages) {
                message.classList.toggle("hidden", directoryItemsCache.length > 0);
            }
        }

        function renderResult(data, shouldScroll = false) {
            const resultArea = document.getElementById("result-area");
            let html = "";

            if (data.steps && data.steps.length > 0) {
                html += `
                    <section class="card full">
                        <h2>Execution Steps</h2>
                        <ol class="steps">
                            ${data.steps.map(step => `<li>${escapeHtml(step)}</li>`).join("")}
                        </ol>
                    </section>
                `;
            }

            if (data.error) {
                html += `
                    <section class="card full">
                        <h2 style="color:#dc2626;">Error / Failure Result</h2>
                        <pre>${escapeHtml(data.error)}</pre>
                        <div class="note">Nếu lỗi xuất hiện sau khi kill node, đây là kết quả đúng: client retry/báo lỗi, không crash.</div>
                    </section>
                `;
            }

            if (data.user) {
                html += `
                    <section class="card full">
                        <h2>User Object Result</h2>
                        <pre>${escapeHtml(JSON.stringify(data.user, null, 2))}</pre>
                    </section>
                `;
            }

            resultArea.innerHTML = html;

            if (shouldScroll && html) {
                resultArea.scrollIntoView({ behavior: "smooth", block: "start" });
            }
        }

        async function refreshState() {
            const response = await fetch("/api/state", { method: "GET" });
            const state = await response.json();
            renderHealth(state.health);
            renderDirectory(state);
        }

        function updateMoveRegionInfo() {
            const newRegionSelect = document.getElementById("new-region");
            const currentRegionText = document.getElementById("current-region");
            const warning = document.getElementById("same-region-warning");
            const manualWarning = document.getElementById("manual-oid-warning");

            if (!newRegionSelect || !currentRegionText) return;

            const oid = syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
            const currentRegion = getRegionForOid(oid);
            currentRegionText.textContent = currentRegion || "UNKNOWN";

            for (const option of newRegionSelect.options) {
                option.disabled = currentRegion ? option.value === currentRegion : false;
            }

            if (currentRegion && newRegionSelect.value === currentRegion) {
                for (const option of newRegionSelect.options) {
                    if (!option.disabled) {
                        newRegionSelect.value = option.value;
                        break;
                    }
                }
            }

            if (warning) {
                warning.style.display = currentRegion && newRegionSelect.value === currentRegion ? "block" : "none";
            }

            if (manualWarning) {
                const inputValue = (document.getElementById("move-oid-input")?.value || "").trim();
                manualWarning.style.display = inputValue && !currentRegion ? "block" : "none";
            }
        }

        document.addEventListener("DOMContentLoaded", function () {
            const refreshBtn = document.getElementById("refresh-btn");
            const generateBtn = document.getElementById("generate-btn");
            const queryForm = document.getElementById("query-form");
            const moveForm = document.getElementById("move-form");
            const createUserForm = document.getElementById("create-user-form");
            const generateCreateOidBtn = document.getElementById("generate-create-oid-btn");
            const querySelect = document.getElementById("query-oid-select");
            const queryInput = document.getElementById("query-oid-input");
            const moveSelect = document.getElementById("move-oid-select");
            const moveInput = document.getElementById("move-oid-input");
            const newRegionSelect = document.getElementById("new-region");
            const killNodeBtn = document.getElementById("kill-node-btn");
            const startNodeBtn = document.getElementById("start-node-btn");
            const failureRegionSelect = document.getElementById("failure-region");

            if (refreshBtn) {
                refreshBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    setBusy(refreshBtn, "Refreshing...");
                    try { await refreshState(); } finally { clearBusy(refreshBtn); }
                });
            }

            if (killNodeBtn) {
                killNodeBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    const region = failureRegionSelect ? failureRegionSelect.value : "EU";
                    if (!confirm(`Kill Node ${region}?`)) return;
                    setBusy(killNodeBtn, "Killing...");
                    try {
                        const response = await fetch("/api/kill-node", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ region })
                        });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(killNodeBtn);
                    }
                });
            }

            if (startNodeBtn) {
                startNodeBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    const region = failureRegionSelect ? failureRegionSelect.value : "EU";
                    setBusy(startNodeBtn, "Starting...");
                    try {
                        const response = await fetch("/api/start-node", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ region })
                        });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(startNodeBtn);
                    }
                });
            }

            if (generateBtn) {
                generateBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    setBusy(generateBtn, "Generating...");
                    try {
                        const response = await fetch("/api/generate-data", { method: "POST" });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(generateBtn);
                    }
                });
            }

            if (queryForm) {
                queryForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = queryForm.querySelector("button[type='submit']");
                    setBusy(button, "Querying...");
                    try {
                        syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                        const formData = new FormData(queryForm);
                        const response = await fetch("/api/query", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (moveForm) {
                moveForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = moveForm.querySelector("button[type='submit']");
                    setBusy(button, "Moving...");
                    try {
                        syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
                        const formData = new FormData(moveForm);
                        const response = await fetch("/api/move", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (generateCreateOidBtn) {
                generateCreateOidBtn.addEventListener("click", function (event) {
                    event.preventDefault();
                    const oidInput = document.getElementById("create-oid");
                    if (oidInput) oidInput.value = generateUuidValue();
                });
            }

            if (createUserForm) {
                createUserForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = createUserForm.querySelector("button[type='submit']");
                    setBusy(button, "Creating...");
                    try {
                        const formData = new FormData(createUserForm);
                        const response = await fetch("/api/create-user", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();

                        if (!data.error && data.user) {
                            const createdOid = data.user.oid || "";
                            const queryInput = document.getElementById("query-oid-input");
                            const moveInput = document.getElementById("move-oid-input");
                            if (queryInput) queryInput.value = createdOid;
                            if (moveInput) moveInput.value = createdOid;
                            createUserForm.reset();
                        }
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (querySelect) {
                querySelect.addEventListener("change", function () {
                    fillManualOidFromSelect("query-oid-select", "query-oid-input");
                    syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                });
            }
            if (queryInput) {
                queryInput.addEventListener("input", function () {
                    syncSelectFromInput("query-oid-select", "query-oid-input");
                    syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                });
            }
            if (moveSelect) {
                moveSelect.addEventListener("change", function () {
                    fillManualOidFromSelect("move-oid-select", "move-oid-input");
                    updateMoveRegionInfo();
                });
            }
            if (moveInput) moveInput.addEventListener("input", updateMoveRegionInfo);
            if (newRegionSelect) newRegionSelect.addEventListener("change", updateMoveRegionInfo);
            refreshState();
        });
    </script>
</head>

<body>
<header>
    <h1>Distributed Social Media Profiles - Demo UI</h1>
    <p>Horizontal Object Fragmentation by Region | OID remains unchanged when moving users</p>
</header>

<main>
    <div class="grid">
        <section class="card">
            <h2>1. System Health</h2>
            <div id="health-box"></div>

            <button id="refresh-btn" type="button">Refresh</button>

            <label style="margin-top: 12px;">Chọn node để test fail case</label>
            <select id="failure-region">
                <option value="NA">Node NA</option>
                <option value="EU" selected>Node EU</option>
                <option value="ASIA">Node ASIA</option>
            </select>

            <button id="kill-node-btn" type="button" style="background:#dc2626;">Kill Selected Node</button>
            <button id="start-node-btn" type="button" style="background:#16a34a;">Restart Selected Node</button>

            <div class="note" style="margin-top: 12px;">
                Có thể kill NA, EU hoặc ASIA. Khi node bị kill, trạng thái node đó sẽ chuyển thành DOWN.
            </div>
        </section>

        <section class="card">
            <h2>2. Directory Mapping Preview</h2>
            <table>
                <tr>
                    <th>OID</th>
                    <th>Region</th>
                </tr>
                <tbody id="directory-preview-body"></tbody>
            </table>

            <p><strong>Total OIDs:</strong> <span id="directory-count">0</span></p>

            <div id="directory-empty-warning" class="note warning-note hidden">
                Chưa đọc được OID nào. Hãy bấm nút Generate Data bên dưới hoặc chạy:
                <br><strong>python generate_data.py</strong>
                <br><button id="generate-btn" type="button">Generate 300 Users</button>
            </div>

            <p class="small">
                Storage: <span id="directory-file"></span>
            </p>
        </section>

        <section class="card">
            <h2>3. Query User by OID</h2>
            <form id="query-form">
                <input type="hidden" name="oid" id="query-oid-final">

                <label>Chọn hoặc nhập OID</label>
                <select id="query-oid-select" style="display:none;"></select>
                <input id="query-oid-input" type="text" list="query-oid-suggestions" placeholder="Chọn/gõ/dán OID, ví dụ: 03b0a9f9-...">
                <datalist id="query-oid-suggestions"></datalist>
                <div class="field-hint">
                    Có thể gõ để hiện gợi ý OID có sẵn hoặc dán OID thủ công. Phần Query chỉ hiển thị OID, không hiển thị region.
                </div>

                <div class="note warning-note no-data-message hidden" style="margin-top: 10px;">
                    Dropdown đang trống vì chưa có dữ liệu trong MySQL Directory table.
                </div>

                <button type="submit">Query User</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Client chỉ nhập/chọn một OID trong cùng một ô. Ở phần Query không hiển thị region trước; hệ thống sẽ hỏi Directory Server để tìm region, sau đó mới gọi đúng Regional Node.
            </div>
        </section>

        <section class="card">
            <h2>4. Move User to Another Region</h2>
            <form id="move-form">
                <input type="hidden" name="oid" id="move-oid-final">

                <label>Chọn hoặc nhập OID</label>
                <select id="move-oid-select" style="display:none;"></select>
                <input id="move-oid-input" type="text" list="move-oid-suggestions" placeholder="Chọn/gõ/dán OID cần move">
                <datalist id="move-oid-suggestions"></datalist>
                <div class="field-hint">
                    Có thể gõ để hiện gợi ý OID có sẵn hoặc dán OID thủ công. Nếu OID có trong Directory, hệ thống sẽ tự hiện khu vực hiện tại.
                </div>

                <div class="note" style="margin-top: 10px;">
                    Khu vực hiện tại theo Directory:
                    <strong id="current-region">...</strong>
                </div>

                <div id="manual-oid-warning" class="note warning-note" style="margin-top: 10px; display:none;">
                    OID nhập tay chưa có trong Directory. Nếu bấm Move, hệ thống sẽ báo lỗi lookup OID.
                </div>

                <label>Region mới</label>
                <select name="new_region" id="new-region">
                    <option value="NA">NA</option>
                    <option value="EU">EU</option>
                    <option value="ASIA">ASIA</option>
                </select>

                <div id="same-region-warning" class="note warning-note" style="margin-top: 10px; display:none;">
                    Region mới đang trùng với khu vực hiện tại. Hãy chọn region khác để chứng minh thao tác move.
                </div>

                <div class="note warning-note no-data-message hidden" style="margin-top: 10px;">
                    Chưa có OID để move. Hãy tạo dữ liệu trước.
                </div>

                <button type="submit">Move User</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Phần này cho phép chọn OID có sẵn hoặc nhập OID thủ công. Khi move, OID không đổi; hệ thống cập nhật Directory và chuyển object sang node mới.
            </div>
        </section>

        <section class="card full">
            <h2>5. Create User Object Manually</h2>
            <form id="create-user-form">
                <label>OID</label>
                <div class="manual-oid-row">
                    <input id="create-oid" name="oid" type="text" placeholder="Nhập OID thủ công hoặc bấm Generate UUID" required>
                    <button id="generate-create-oid-btn" type="button">Generate UUID</button>
                </div>
                <div class="field-hint">
                    Nếu OID đã tồn tại trong Directory, hệ thống sẽ báo trùng OID và không tạo user mới.
                </div>

                <label>Username</label>
                <input name="username" type="text" placeholder="Ví dụ: hoang_demo" required>

                <label>Bio</label>
                <input name="bio" type="text" placeholder="Mô tả ngắn về user object">

                <label>Region</label>
                <select name="region" required>
                    <option value="NA">NA</option>
                    <option value="EU">EU</option>
                    <option value="ASIA">ASIA</option>
                </select>

                <label>Interests</label>
                <input name="interests" type="text" placeholder="Ví dụ: music, football, ai">
                <div class="field-hint">
                    Nhập các sở thích cách nhau bằng dấu phẩy. Ví dụ: music, football, ai
                </div>

                <button type="submit">Create User Object</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Chức năng này thêm một User object mới vào Regional Node đã chọn, sau đó đăng ký OID vào Directory Server.
                Nếu OID bị trùng, hệ thống báo lỗi và không ghi đè dữ liệu cũ.
            </div>
        </section>

        <div id="result-area" class="full"></div>
    </div>
</main>
</body>
</html>
"""


# ========================= ROUTES =========================

@app.route("/", methods=["GET"])
def index():
    return render_template_string(HTML)


@app.route("/api/state", methods=["GET"])
def api_state():
    return jsonify(get_ui_state())


@app.route("/api/generate-data", methods=["POST"])
def api_generate_data():
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "generate_data.py")],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )

        output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")

        return jsonify({
            "steps": [
                "Run generate_data.py to insert 300 users into MySQL.",
                output.strip() or "No output returned.",
                "Refresh Directory Mapping Preview after generation."
            ],
            "error": None if result.returncode == 0 else output.strip(),
            "user": None,
        })

    except Exception as exc:
        return jsonify({
            "steps": ["Failed to run generate_data.py from Demo UI."],
            "error": str(exc),
            "user": None,
        })


@app.route("/api/create-user", methods=["POST"])
def api_create_user():
    oid = request.form.get("oid", "").strip()
    username = request.form.get("username", "").strip()
    bio = request.form.get("bio", "").strip()
    region = request.form.get("region", "").strip().upper()
    interests_text = request.form.get("interests", "").strip()

    user, steps, error = create_user_object_manually(
        oid=oid,
        username=username,
        bio=bio,
        region=region,
        interests_text=interests_text,
    )

    return jsonify({
        "steps": steps,
        "error": error,
        "user": user,
    })


@app.route("/api/query", methods=["POST"])
def api_query():
    oid = request.form.get("oid", "").strip()
    if not oid:
        return jsonify({"steps": [], "error": "OID is required. Directory is empty or no OID was selected.", "user": None})

    user, steps, error = query_user_by_oid(oid)
    return jsonify({"steps": steps, "error": error, "user": user})


@app.route("/api/move", methods=["POST"])
def api_move():
    oid = request.form.get("oid", "").strip()
    new_region = request.form.get("new_region", "").strip()

    if not oid:
        return jsonify({"steps": [], "error": "OID is required. Directory is empty or no OID was selected.", "user": None})
    if not new_region:
        return jsonify({"steps": [], "error": "New region is required.", "user": None})

    user, steps, error = move_user(oid, new_region)
    return jsonify({"steps": steps, "error": error, "user": user})


@app.route("/api/kill-node", methods=["POST"])
def api_kill_node():
    data = request.get_json(silent=True) or {}
    region = data.get("region", "EU").upper()
    ok, message = kill_node_process(region)

    return jsonify({
        "steps": [
            f"Requested failure demo: Kill Node {region}.",
            message,
            "Refresh System Health to verify node status.",
            "Now query an OID that belongs to the killed node to show controlled failure.",
        ],
        "error": None if ok else message,
        "user": None,
    })


@app.route("/api/start-node", methods=["POST"])
def api_start_node():
    data = request.get_json(silent=True) or {}
    region = data.get("region", "EU").upper()
    ok, message = start_node_process(region)

    return jsonify({
        "steps": [
            f"Requested restart: Node {region}.",
            message,
            "Refresh System Health to verify node status.",
            "Query the same OID again to prove recovery.",
        ],
        "error": None if ok else message,
        "user": None,
    })


if __name__ == "__main__":
    print("Demo UI running at http://127.0.0.1:8000")
    print("Project folder:", BASE_DIR)
    print("Storage: MySQL table: directory")
    print("Make sure Directory Server and all Regional Nodes are already running.")
    app.run(host="127.0.0.1", port=8000, debug=False, use_reloader=False)
