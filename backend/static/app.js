// --- Configuration & Constants ---
const API_BASE = '/api/v1/generate';
const AUTH_BASE = '/api/v1/auth';

// --- State Variables ---
let currentUsername = null;
let activeJobId = null;
let pollingInterval = null;
let knownFiles = new Set();
let lastStatusMsg = '';
let lastGenerateResult = null;

// Workspace Files State
let activeRepoFiles = []; // list of {path, language, original_content, documented_content}
let selectedFilePath = null;
let activeEditorTab = 'original'; // 'original' | 'documented'

// LLM & Git Session States
let linkedProviders = {
    gemini: null,
    chatgpt: null,
    github: null,
    gitlab: null
};

// --- Fun Loading Messages ---
const FUN_MESSAGES = [
    "Parsing abstract syntax trees...",
    "Traversing dependency graphs...",
    "Extracting function signatures...",
    "Analyzing code complexity metrics...",
    "Building documentation hierarchy...",
    "Cross-referencing module imports...",
    "Generating class relationship diagrams...",
    "Scanning for undocumented endpoints...",
    "Resolving circular dependencies...",
    "Mapping inheritance chains...",
    "Indexing type annotations...",
    "Computing cyclomatic complexity...",
    "Profiling execution paths...",
    "Detecting design patterns...",
    "Validating API contracts...",
    "Formatting markdown output...",
    "Compiling documentation artifacts...",
    "Running static analysis passes...",
    "Optimizing documentation structure...",
    "Finalizing documentation bundle...",
];

let funTextInterval = null;

// Pipeline stages for the loading overlay
const PIPELINE_STAGES = [
    { id: 'fetch',      label: 'Fetching Repository',       icon: '📥' },
    { id: 'parse',      label: 'Parsing Code Structure',     icon: '🔍' },
    { id: 'docstrings', label: 'Generating Docstrings',      icon: '✍️' },
    { id: 'readme',     label: 'Writing README.md',          icon: '📄' },
    { id: 'api_docs',   label: 'Generating API Reference',   icon: '📚' },
    { id: 'compile',    label: 'Compiling Output',           icon: '📦' },
];

// --- DOM Elements ---
const loginScreen = document.getElementById('login-screen');
const loginForm = document.getElementById('login-form');
const loginUsernameInput = document.getElementById('login-username');
const loginPasswordInput = document.getElementById('login-password');

const ideWorkspace = document.getElementById('ide-workspace');
const repoSelector = document.getElementById('repo-selector');
const manualRepoUrlInput = document.getElementById('manual-repo-url');
const maxFilesInput = document.getElementById('max-files');
const ideRepoForm = document.getElementById('ide-repo-form');
const ideSubmitBtn = document.getElementById('ide-submit-btn');

const fileTreeContainer = document.getElementById('file-tree-container');
const editorFileTitle = document.getElementById('editor-file-title');
const editorContentArea = document.getElementById('editor-content-area');

// Active progress overlay (inside docs pane)
const activeProgressOverlay = document.getElementById('active-progress-overlay');
const overlayPhase = document.getElementById('overlay-phase');
const overlayProgressBar = document.getElementById('overlay-progress-bar');
const overlayProgressPercent = document.getElementById('overlay-progress-percent');
const overlayMessage = document.getElementById('overlay-message');
const scannerGrid = document.getElementById('scanner-grid');

// Full-screen generation overlay
const generationOverlay = document.getElementById('generation-overlay');
const genLlmBadge = document.getElementById('gen-llm-badge');
const genProgressBar = document.getElementById('gen-progress-bar');
const genProgressPercent = document.getElementById('gen-progress-percent');
const genStageList = document.getElementById('gen-stage-list');
const genFunText = document.getElementById('gen-fun-text');
const genFileScanner = document.getElementById('gen-file-scanner');
const genScannerGrid = document.getElementById('gen-scanner-grid');
const genAsciiArt = document.getElementById('gen-ascii-art');

// Docs output
const readmeOutput = document.getElementById('readme-output');
const apiOutput = document.getElementById('api-output');
const summaryOutput = document.getElementById('summary-output');

// Terminal elements
const terminalBody = document.getElementById('ide-terminal-body');
const terminalPushBtn = document.getElementById('terminal-push-btn');
const terminalDownloadBtn = document.getElementById('terminal-download-btn');
const terminalJobBadge = document.getElementById('terminal-job-badge');

// --- Initialization ---
async function checkAuthSession() {
    try {
        const response = await fetch(`${AUTH_BASE}/me`);
        if (response.ok) {
            const data = await response.json();
            loginToWorkspace(data.username, data.linked_providers);
        }
    } catch (e) {
        console.log("No active session found.");
    }
}

// Handle Login
loginForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const username = loginUsernameInput.value.trim();
    const password = loginPasswordInput.value.trim();

    try {
        const response = await fetch(`${AUTH_BASE}/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password })
        });

        if (response.ok) {
            const data = await response.json();
            showToast('Access granted. Initializing console...', 'success');
            loginToWorkspace(data.username, null);
        } else {
            const err = await response.json();
            showToast(err.detail || 'Access denied.', 'error');
        }
    } catch (err) {
        showToast('Authentication server connection error.', 'error');
    }
});

function loginToWorkspace(username, providers) {
    currentUsername = username;
    loginScreen.style.display = 'none';
    ideWorkspace.style.display = 'flex';
    
    writeLog(`[SYSTEM] User authenticated as '${username}'.`, 'system');
    writeLog(`[SYSTEM] Initializing VS Code layout panels...`, 'info');

    if (providers) {
        updateProvidersState(providers);
    } else {
        refreshSessionDetails();
    }
}

function handleLogout() {
    currentUsername = null;
    ideWorkspace.style.display = 'none';
    loginScreen.style.display = 'flex';
    showToast('Logged out successfully.', 'info');
}

async function refreshSessionDetails() {
    try {
        const response = await fetch(`${AUTH_BASE}/me`);
        if (response.ok) {
            const data = await response.json();
            updateProvidersState(data.linked_providers);
            updateGDriveIndicator(data.gdrive_connected);
        }
    } catch (e) {
        console.error("Failed to refresh session:", e);
    }
}

function updateGDriveIndicator(connected) {
    const indicator = document.getElementById('gdrive-indicator');
    const label = document.getElementById('gdrive-label');
    if (connected) {
        indicator.className = 'indicator-dot green';
        label.innerText = 'Status: Cloud Drive Connected (5TB)';
    } else {
        indicator.className = 'indicator-dot red';
        label.innerText = 'Status: Local Cache Fallback';
    }
}

function updateProvidersState(providers) {
    linkedProviders = providers;

    // Update LLM Indicators
    updateConnectionIndicator('chatgpt', providers.chatgpt);
    updateConnectionIndicator('gemini', providers.gemini);

    // Update Git label
    const gitLabel = document.getElementById('git-provider-label');
    const gitIndicator = document.getElementById('git-indicator');
    
    if (providers.github) {
        gitLabel.innerText = `Linked: GitHub (${providers.github})`;
        gitIndicator.className = 'indicator-dot green';
        loadGitRepositories();
    } else if (providers.gitlab) {
        gitLabel.innerText = `Linked: GitLab (${providers.gitlab})`;
        gitIndicator.className = 'indicator-dot green';
        loadGitRepositories();
    } else {
        gitLabel.innerText = 'Linked: None';
        gitIndicator.className = 'indicator-dot red';
        repoSelector.innerHTML = '<option value="">-- Connect Git First --</option>';
    }
}

function updateConnectionIndicator(provider, identity) {
    const indicator = document.getElementById(`${provider}-indicator`);
    const label = document.getElementById(`${provider}-label`);
    if (!indicator || !label) return;

    if (identity) {
        indicator.className = 'indicator-dot green';
        label.innerText = `Status: Connected (${identity})`;
    } else {
        indicator.className = 'indicator-dot red';
        label.innerText = 'Status: Not Connected';
    }
}

// Load Repositories from API
async function loadGitRepositories() {
    try {
        const response = await fetch(`${API_BASE}/repos`);
        if (response.ok) {
            const repos = await response.json();
            repoSelector.innerHTML = '';
            repos.forEach(repo => {
                const opt = document.createElement('option');
                opt.value = `https://github.com/${repo}`;
                if (linkedProviders.gitlab) {
                    opt.value = `https://gitlab.com/${repo}`;
                }
                opt.innerText = repo;
                repoSelector.appendChild(opt);
            });
            handleRepoSelectChange();
        }
    } catch (e) {
        console.error("Failed to load repo list:", e);
    }
}

repoSelector.addEventListener('change', handleRepoSelectChange);

function handleRepoSelectChange() {
    if (repoSelector.value) {
        manualRepoUrlInput.value = repoSelector.value;
    }
}

// --- BROWSER LAUNCH FOR LLM LOGIN ---
async function launchBrowser(provider) {
    showToast(`Opening ${provider} browser for login...`, 'info');
    writeLog(`[SYSTEM] Launching headed browser for ${provider}. Please log in in the opened window.`, 'system');
    
    try {
        const response = await fetch(`${AUTH_BASE}/launch-browser?provider=${provider}`);
        if (response.ok) {
            const data = await response.json();
            showToast(data.message, 'success');
            writeLog(`[BROWSER] ${data.message}`, 'system');
            
            // Update indicator
            updateConnectionIndicator(provider, 'Browser Session');
            
            // Also update the LLM provider select
            const select = document.getElementById('llm-provider-select');
            if (provider === 'chatgpt') select.value = 'openai';
            else if (provider === 'gemini') select.value = 'gemini';
            
            // Save the provider setting
            await handleLLMProviderChange();
            refreshSessionDetails();
        } else {
            const err = await response.json();
            showToast(err.detail || 'Failed to launch browser.', 'error');
        }
    } catch (e) {
        showToast('Failed to connect to backend for browser launch.', 'error');
        writeLog(`[ERROR] Browser launch failed: ${e}`, 'error');
    }
}

async function checkBrowserStatus(provider) {
    writeLog(`[SYSTEM] Checking ${provider} browser login status...`, 'info');
    try {
        const response = await fetch(`${AUTH_BASE}/browser-status?provider=${provider}`);
        if (response.ok) {
            const data = await response.json();
            if (data.authenticated) {
                showToast(`${provider} is authenticated!`, 'success');
                updateConnectionIndicator(provider, 'Browser Session (Verified)');
            } else {
                showToast(`${provider}: ${data.message}`, 'error');
            }
            writeLog(`[BROWSER] ${provider}: ${data.message}`, data.authenticated ? 'system' : 'warn');
        }
    } catch (e) {
        showToast('Failed to check browser status.', 'error');
    }
}

// --- GITHUB/GITLAB OAUTH POPUPS (kept for git providers) ---
window.openOAuth = function(provider) {
    let url = '';
    if (provider === 'github') url = 'oauth_github.html';
    else if (provider === 'gitlab') url = 'oauth_gitlab.html';
    else return; // LLM providers use browser launch now

    const width = 500;
    const height = 600;
    const left = (screen.width - width) / 2;
    const top = (screen.height - height) / 2;

    window.open(url, `Link ${provider}`, `width=${width},height=${height},top=${top},left=${left}`);
};

// Listen to message events from OAuth popups (for GitHub/GitLab only now)
window.addEventListener('message', async (event) => {
    if (event.data && event.data.type === 'oauth-success') {
        const { provider, email, username } = event.data;
        const identity = email || username || 'Authorized User';

        showToast(`Connected successfully to ${provider.toUpperCase()}!`, 'success');
        writeLog(`[OAUTH] Linking provider '${provider}' with identity '${identity}'...`, 'system');

        try {
            const response = await fetch(`${AUTH_BASE}/link-provider`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ provider, identity })
            });

            if (response.ok) {
                let updatePayload = {};
                if (provider === 'github') {
                    updatePayload = { github_token: 'mock-github-token' };
                } else if (provider === 'gitlab') {
                    updatePayload = { gitlab_token: 'mock-gitlab-token' };
                }

                if (Object.keys(updatePayload).length > 0) {
                    await fetch(`${AUTH_BASE}/settings`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(updatePayload)
                    });
                }

                refreshSessionDetails();
            }
        } catch (e) {
            writeLog(`[ERROR] Failed to save linked provider setting: ${e}`, 'error');
        }
    }
});

async function handleLLMProviderChange() {
    const provider = document.getElementById('llm-provider-select').value;
    try {
        await fetch(`${AUTH_BASE}/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ llm_provider: provider })
        });
        writeLog(`[SYSTEM] Swapped LLM provider to '${provider.toUpperCase()}'.`, 'system');
        showToast(`Active LLM: ${provider.toUpperCase()}`, 'info');
    } catch (e) {
        showToast('Failed to update LLM configuration.', 'error');
    }
}

// --- SIDEBAR TABS SWITCHING ---
window.switchSidebarTab = function(tabId) {
    document.querySelectorAll('.activity-icon').forEach(btn => {
        btn.classList.remove('active');
    });
    document.querySelectorAll('.sidebar-tab').forEach(tab => {
        tab.classList.remove('active');
    });

    const clickedBtn = Array.from(document.querySelectorAll('.activity-icon')).find(
        btn => btn.getAttribute('onclick') && btn.getAttribute('onclick').includes(tabId)
    );
    if (clickedBtn) clickedBtn.classList.add('active');

    const targetTab = document.getElementById(tabId);
    if (targetTab) targetTab.classList.add('active');
};

// --- WORKSPACE VIEWERS TAB SWITCHING ---
window.switchDocTab = function(tabId) {
    document.querySelectorAll('.doc-tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    document.querySelectorAll('.doc-tab-content').forEach(pane => {
        pane.classList.remove('active');
    });

    const clickedBtn = Array.from(document.querySelectorAll('.doc-tab-btn')).find(
        btn => btn.getAttribute('onclick') && btn.getAttribute('onclick').includes(tabId)
    );
    if (clickedBtn) clickedBtn.classList.add('active');

    const targetPane = document.getElementById(tabId);
    if (targetPane) targetPane.classList.add('active');
};

window.switchEditorTab = function(tab) {
    activeEditorTab = tab;
    document.getElementById('btn-orig-code').classList.remove('active');
    document.getElementById('btn-doc-code').classList.remove('active');
    
    if (tab === 'original') {
        document.getElementById('btn-orig-code').classList.add('active');
    } else {
        document.getElementById('btn-doc-code').classList.add('active');
    }
    
    renderSelectedFileCode();
};

// --- Terminal Logs ---
function writeLog(message, type = 'info') {
    const timestamp = new Date().toISOString().split('T')[1].slice(0, 8);
    const line = document.createElement('div');
    line.className = `terminal-line ${type}`;
    line.innerText = `[${timestamp}] ${message}`;
    terminalBody.appendChild(line);
    terminalBody.scrollTop = terminalBody.scrollHeight;
}

// --- Toast Notifications ---
function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `brutal-toast ${type}`;
    toast.innerHTML = `
        <span>${message}</span>
        <button class="toast-close" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 4000);
}

// ═══════════════════════════════════════════════════════════════
//  GENERATION FLOW — Full-Screen Overlay + Backend Pipeline
// ═══════════════════════════════════════════════════════════════

ideRepoForm.addEventListener('submit', async (e) => {
    e.preventDefault();

    const repoUrl = manualRepoUrlInput.value.trim();
    if (!repoUrl) {
        showToast('Please enter or select a repository URL.', 'error');
        return;
    }

    // Reset state
    activeJobId = null;
    knownFiles.clear();
    activeRepoFiles = [];
    selectedFilePath = null;
    lastGenerateResult = null;
    scannerGrid.innerHTML = '';
    fileTreeContainer.innerHTML = '<div class="empty-tree-message">Scanning repository tree...</div>';
    
    // Clear Outputs
    readmeOutput.innerHTML = '<div class="empty-state"><h3>README compiling...</h3></div>';
    apiOutput.innerHTML = '<div class="empty-state"><h3>API Reference compiling...</h3></div>';
    summaryOutput.innerHTML = '<div class="empty-state"><h3>Summary compiling...</h3></div>';
    
    // UI adjustments
    ideSubmitBtn.disabled = true;
    ideSubmitBtn.innerText = 'Initializing Agent...';
    terminalJobBadge.innerText = 'Running';
    terminalJobBadge.className = 'badge magenta animate-pulse';
    terminalPushBtn.style.display = 'none';
    terminalDownloadBtn.style.display = 'none';

    // Show full-screen generation overlay
    showGenerationOverlay(repoUrl);

    // Also show the inline progress overlay in docs pane
    activeProgressOverlay.style.display = 'flex';
    progressBarUpdate(0, 'Queued');
    writeLog(`[SYSTEM] Starting pipeline run for: ${repoUrl}`, 'system');

    // Build payload
    const payload = {
        repo_url: repoUrl,
        language: 'auto',
        include_docstrings: true,
        include_readme: true,
        include_api_docs: true,
        max_files: parseInt(maxFilesInput.value, 10) || 10
    };

    try {
        const response = await fetch(`${API_BASE}/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        if (response.status === 202) {
            const data = await response.json();
            activeJobId = data.job_id;
            writeLog(`[SYSTEM] Worker initialized: Job ID ${activeJobId}`, 'system');
            startPolling(activeJobId);
        } else {
            const err = await response.text();
            throw new Error(err || 'Worker generation initialization failed.');
        }
    } catch (err) {
        showToast(err.message, 'error');
        writeLog(`[ERROR] Job fail: ${err.message}`, 'error');
        hideGenerationOverlay();
        resetJobUI(false);
    }
});

// --- Generation Overlay Control ---

function showGenerationOverlay(repoUrl) {
    // Determine active LLM provider
    const llmSelect = document.getElementById('llm-provider-select');
    const provider = llmSelect ? llmSelect.value : 'ollama';
    let providerLabel = 'OLLAMA';
    if (provider === 'openai') providerLabel = 'CHATGPT';
    else if (provider === 'gemini') providerLabel = 'GEMINI';
    
    genLlmBadge.innerText = providerLabel;
    genProgressBar.style.width = '0%';
    genProgressPercent.innerText = '0%';
    
    // Build stage list
    genStageList.innerHTML = '';
    PIPELINE_STAGES.forEach((stage, idx) => {
        const div = document.createElement('div');
        div.className = 'gen-stage-item waiting';
        div.id = `gen-stage-${stage.id}`;
        div.innerHTML = `
            <span class="gen-stage-icon">${stage.icon}</span>
            <span>${stage.label}</span>
        `;
        genStageList.appendChild(div);
    });
    
    // Reset file scanner
    genScannerGrid.innerHTML = '';
    genFileScanner.style.display = 'none';

    // Update ASCII art with repo name
    const repoName = repoUrl.split('/').pop() || 'repository';
    genAsciiArt.innerHTML = `<pre>
    ╔══════════════════════════════════════════╗
    ║   AutoDoc Agent Pipeline Running...      ║
    ║   Repo: ${repoName.padEnd(32)}║
    ║   ▓▓▓▓▓▓░░░░░░░░░░░░░░░░░  Fetching     ║
    ╚══════════════════════════════════════════╝</pre>`;

    // Start fun text rotation
    let funIdx = 0;
    genFunText.innerText = FUN_MESSAGES[0];
    if (funTextInterval) clearInterval(funTextInterval);
    funTextInterval = setInterval(() => {
        funIdx = (funIdx + 1) % FUN_MESSAGES.length;
        genFunText.style.opacity = '0';
        setTimeout(() => {
            genFunText.innerText = FUN_MESSAGES[funIdx];
            genFunText.style.opacity = '1';
        }, 200);
    }, 3000);

    generationOverlay.style.display = 'flex';
}

function hideGenerationOverlay() {
    generationOverlay.style.display = 'none';
    if (funTextInterval) {
        clearInterval(funTextInterval);
        funTextInterval = null;
    }
}

function updateGenOverlayProgress(progress, status, message) {
    genProgressBar.style.width = `${progress}%`;
    genProgressPercent.innerText = `${progress}%`;
    
    // Map status to stage
    const stageMap = {
        'fetching': 'fetch',
        'parsing': 'parse',
        'generating_docstrings': 'docstrings',
        'writing_readme': 'readme',
        'generating_api_docs': 'api_docs',
        'compiling': 'compile',
        'done': 'compile',
    };
    
    const activeStageId = stageMap[status] || null;
    
    PIPELINE_STAGES.forEach(stage => {
        const el = document.getElementById(`gen-stage-${stage.id}`);
        if (!el) return;
        
        const stageIdx = PIPELINE_STAGES.findIndex(s => s.id === stage.id);
        const activeIdx = PIPELINE_STAGES.findIndex(s => s.id === activeStageId);
        
        if (activeIdx >= 0) {
            if (stageIdx < activeIdx) {
                el.className = 'gen-stage-item done';
                el.querySelector('.gen-stage-icon').innerText = '✅';
            } else if (stageIdx === activeIdx) {
                el.className = 'gen-stage-item active';
            } else {
                el.className = 'gen-stage-item waiting';
            }
        }
    });

    // Update ASCII art progress bar
    const filled = Math.round(progress / 5);
    const empty = 20 - filled;
    const barStr = '▓'.repeat(filled) + '░'.repeat(empty);
    const statusLabel = (status || 'processing').toUpperCase();
    const repoName = (manualRepoUrlInput.value.trim().split('/').pop() || 'repository');
    genAsciiArt.innerHTML = `<pre>
    ╔══════════════════════════════════════════╗
    ║   AutoDoc Agent Pipeline Running...      ║
    ║   Repo: ${repoName.padEnd(32)}║
    ║   ${barStr}  ${statusLabel.padEnd(13)}║
    ╚══════════════════════════════════════════╝</pre>`;
}

function updateGenOverlayFiles(files) {
    genFileScanner.style.display = 'block';
    files.forEach(file => {
        let card = document.getElementById(`gen-scan-${file.path.replace(/[^a-zA-Z0-9]/g, '_')}`);
        if (!card) {
            card = document.createElement('div');
            card.id = `gen-scan-${file.path.replace(/[^a-zA-Z0-9]/g, '_')}`;
            card.className = 'file-scan-card';
            genScannerGrid.appendChild(card);
        }

        let statusClass = '';
        let statusEmoji = '⏳';
        if (file.status === 'scanning') { statusClass = 'scanning'; statusEmoji = '🔍'; }
        else if (file.status === 'parsing' || file.status === 'documenting') { statusClass = 'documenting'; statusEmoji = '✍'; }
        else if (file.status === 'done') { statusClass = 'done'; statusEmoji = '✅'; }

        card.className = `file-scan-card ${statusClass}`;
        card.innerHTML = `
            <span class="file-name" title="${file.path}">${file.path.split('/').pop()}</span>
            <span class="file-status">${statusEmoji} ${file.status.toUpperCase()}</span>
        `;
    });
}

// --- Polling ---

function progressBarUpdate(percent, phase) {
    overlayProgressBar.style.width = `${percent}%`;
    overlayProgressPercent.innerText = `${percent}%`;
    overlayPhase.innerText = phase;
}

function startPolling(jobId) {
    if (pollingInterval) clearInterval(pollingInterval);
    pollingInterval = setInterval(() => pollJobStatus(jobId), 2000);
}

function stopPolling() {
    if (pollingInterval) {
        clearInterval(pollingInterval);
        pollingInterval = null;
    }
}

async function pollJobStatus(jobId) {
    try {
        const response = await fetch(`${API_BASE}/${jobId}`);
        if (!response.ok) throw new Error(`HTTP Error: ${response.status}`);
        
        const data = await response.json();
        
        progressBarUpdate(data.progress, data.status.toUpperCase());
        overlayMessage.innerText = data.message;

        // Update full-screen overlay
        updateGenOverlayProgress(data.progress, data.status, data.message);

        if (data.message && data.message !== lastStatusMsg) {
            lastStatusMsg = data.message;
            writeLog(data.message, data.status === 'error' ? 'error' : 'info');
        }

        // Live visual tree scanner grid population
        if (data.files) {
            updateLiveScanner(data.files);
            updateGenOverlayFiles(data.files);
        }

        if (data.status === 'done') {
            stopPolling();
            writeLog(`[SYSTEM] Pipeline run complete!`, 'system');
            showToast('Documentation generated successfully!', 'success');
            
            processCompletedResults(data.result);
            hideGenerationOverlay();
            resetJobUI(true);
        } else if (data.status === 'error') {
            stopPolling();
            writeLog(`[ERROR] Pipeline failed: ${data.message}`, 'error');
            showToast('Generation execution failed.', 'error');
            hideGenerationOverlay();
            resetJobUI(false);
        }
    } catch (e) {
        stopPolling();
        writeLog(`[ERROR] Polling failed: ${e.message}`, 'error');
        showToast('Disconnect error.', 'error');
        hideGenerationOverlay();
        resetJobUI(false);
    }
}

function updateLiveScanner(files) {
    files.forEach(file => {
        if (!knownFiles.has(file.path)) {
            knownFiles.add(file.path);
            writeLog(`[PARSER] Scanned code file: ${file.path}`, 'system');
            
            activeRepoFiles.push({
                path: file.path,
                language: file.path.endsWith('.py') ? 'python' : 'javascript',
                original_content: 'Fetching...',
                documented_content: 'Fetching...'
            });
        }

        let card = document.getElementById(`scanner-${file.path.replace(/[^a-zA-Z0-9]/g, '_')}`);
        if (!card) {
            card = document.createElement('div');
            card.id = `scanner-${file.path.replace(/[^a-zA-Z0-9]/g, '_')}`;
            card.className = 'file-scan-card';
            scannerGrid.appendChild(card);
        }

        let statusClass = '';
        let statusEmoji = '⏳';
        if (file.status === 'scanning') { statusClass = 'scanning'; statusEmoji = '🔍'; }
        else if (file.status === 'parsing' || file.status === 'documenting') { statusClass = 'documenting'; statusEmoji = '✍'; }
        else if (file.status === 'done') { statusClass = 'done'; statusEmoji = '✅'; }

        card.className = `file-scan-card ${statusClass}`;
        card.innerHTML = `
            <span class="file-name" title="${file.path}">${file.path.split('/').pop()}</span>
            <span class="file-status">${statusEmoji} ${file.status.toUpperCase()}</span>
        `;
    });
}

function resetJobUI(success = false) {
    ideSubmitBtn.disabled = false;
    ideSubmitBtn.innerText = 'Document Code ⚡';
    
    activeProgressOverlay.style.display = 'none';
    
    if (success) {
        terminalJobBadge.innerText = 'Success';
        terminalJobBadge.className = 'badge teal';
        terminalPushBtn.style.display = 'inline-block';
        terminalDownloadBtn.style.display = 'inline-block';
    } else {
        terminalJobBadge.innerText = 'Failed';
        terminalJobBadge.className = 'badge red';
        terminalPushBtn.style.display = 'none';
        terminalDownloadBtn.style.display = 'none';
    }
}

// --- Process outputs and populate File Explorer + Editor ---
function processCompletedResults(result) {
    if (!result) return;
    lastGenerateResult = result;

    activeRepoFiles = result.file_docs.map(doc => ({
        path: doc.path,
        language: doc.language,
        original_content: doc.original_content,
        documented_content: doc.documented_content
    }));

    renderExplorerTree();

    if (result.readme_content) {
        readmeOutput.innerHTML = renderMarkdown(result.readme_content);
    } else {
        readmeOutput.innerHTML = '<div class="empty-state"><h3>No README generated.</h3></div>';
    }

    if (result.api_docs_content) {
        apiOutput.innerHTML = renderMarkdown(result.api_docs_content);
    } else {
        apiOutput.innerHTML = '<div class="empty-state"><h3>No API Reference generated.</h3></div>';
    }

    let summaryHtml = `
        <h1 class="md-h1">Documentation Summary</h1>
        <p class="md-p">Repository: <strong>${result.repo_name}</strong></p>
        <p class="md-p">Processed Files: <strong>${result.files_processed}</strong></p>
        <p class="md-p">Functions Documented: <strong>${result.total_functions}</strong></p>
        <p class="md-p">Classes Documented: <strong>${result.total_classes}</strong></p>
        <h2 class="md-h2">Workspace File Tree</h2>
        <ul style="list-style-type: square; margin-left: 20px; margin-bottom: 20px;">
    `;
    
    result.file_docs.forEach(doc => {
        summaryHtml += `
            <li class="md-li">
                <strong>${doc.path}</strong> — ${doc.functions_documented} functions, ${doc.classes_documented} classes documented.
            </li>
        `;
    });
    summaryHtml += '</ul>';
    summaryOutput.innerHTML = summaryHtml;

    if (activeRepoFiles.length > 0) {
        selectFile(activeRepoFiles[0].path);
    }

    switchDocTab('readme-pane');
}

function renderExplorerTree() {
    fileTreeContainer.innerHTML = '';
    
    if (activeRepoFiles.length === 0) {
        fileTreeContainer.innerHTML = '<div class="empty-tree-message">No files scanned.</div>';
        return;
    }

    activeRepoFiles.forEach(file => {
        const item = document.createElement('div');
        item.className = 'file-tree-item';
        item.id = `tree-${file.path.replace(/[^a-zA-Z0-9]/g, '_')}`;
        
        let icon = file.path.endsWith('.py') ? '🐍' : '📜';
        
        item.innerHTML = `
            <span>${icon}</span>
            <span>${file.path}</span>
        `;
        
        item.addEventListener('click', () => selectFile(file.path));
        fileTreeContainer.appendChild(item);
    });
}

function selectFile(filePath) {
    selectedFilePath = filePath;
    
    document.querySelectorAll('.file-tree-item').forEach(el => el.classList.remove('active'));
    const item = document.getElementById(`tree-${filePath.replace(/[^a-zA-Z0-9]/g, '_')}`);
    if (item) item.classList.add('active');

    editorFileTitle.innerText = `Workspace / ${filePath}`;
    renderSelectedFileCode();
}

function renderSelectedFileCode() {
    if (!selectedFilePath) {
        editorContentArea.innerText = 'Select a file from the explorer sidebar to view its source code.';
        return;
    }

    const file = activeRepoFiles.find(f => f.path === selectedFilePath);
    if (!file) {
        editorContentArea.innerText = 'Error loading file content.';
        return;
    }

    let code = (activeEditorTab === 'original') ? file.original_content : file.documented_content;
    editorContentArea.innerText = code;
}

// ═══════════════════════════════════════════════════════════════
//  DOWNLOAD ALL — creates a zip-like download of generated docs
// ═══════════════════════════════════════════════════════════════

function handleDownloadAll() {
    if (!lastGenerateResult) {
        showToast('No generated documentation to download.', 'error');
        return;
    }

    const result = lastGenerateResult;
    writeLog(`[DOWNLOAD] Preparing documentation files for download...`, 'system');

    // Download README.md
    if (result.readme_content) {
        downloadFile('README.md', result.readme_content);
        writeLog(`[DOWNLOAD] README.md saved`, 'info');
    }

    // Download API_REFERENCE.md
    if (result.api_docs_content) {
        downloadFile('API_REFERENCE.md', result.api_docs_content);
        writeLog(`[DOWNLOAD] API_REFERENCE.md saved`, 'info');
    }

    // Download SUMMARY.md
    let summaryText = `# Documentation Summary — ${result.repo_name}\n\n`;
    summaryText += `Files Processed: ${result.files_processed}\n`;
    summaryText += `Functions Documented: ${result.total_functions}\n`;
    summaryText += `Classes Documented: ${result.total_classes}\n\n`;
    result.file_docs.forEach(doc => {
        summaryText += `- ${doc.path} — ${doc.functions_documented} functions, ${doc.classes_documented} classes\n`;
    });
    downloadFile('SUMMARY.md', summaryText);
    writeLog(`[DOWNLOAD] SUMMARY.md saved`, 'info');

    showToast('All documentation files downloaded!', 'success');
}

function downloadFile(filename, content) {
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

// ═══════════════════════════════════════════════════════════════
//  TERMINAL ACTION: GIT PUSH
// ═══════════════════════════════════════════════════════════════

async function handleGitPush() {
    const repoUrl = manualRepoUrlInput.value.trim();
    const provider = (repoUrl.includes("github.com") || repoUrl.includes("github")) ? "github" : "gitlab";
    
    terminalPushBtn.disabled = true;
    terminalPushBtn.innerText = 'Pushing...';

    writeLog(`[GIT] git status`, 'info');
    writeLog(`[GIT] Changes detected: README.md, docs/API_REFERENCE.md`, 'info');
    await sleep(600);
    
    writeLog(`[GIT] git checkout -b documentation`, 'info');
    writeLog(`[GIT] Switched to branch 'documentation'`, 'info');
    await sleep(600);
    
    writeLog(`[GIT] git add .`, 'info');
    writeLog(`[GIT] git commit -m "docs: add auto-generated documentation [skip ci]"`, 'info');
    writeLog(`[GIT] [documentation commits-sha] docs: add auto-generated documentation`, 'info');
    await sleep(800);
    
    writeLog(`[GIT] git push origin documentation`, 'info');
    writeLog(`[GIT] Pushing commits to remote tracking branch...`, 'info');

    try {
        const payload = {
            repo_url: repoUrl,
            readme_content: lastGenerateResult ? lastGenerateResult.readme_content : readmeOutput.innerText,
            api_docs_content: lastGenerateResult ? lastGenerateResult.api_docs_content : apiOutput.innerText
        };

        const response = await fetch(`${API_BASE}/push`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        if (response.ok) {
            const data = await response.json();
            writeLog(`[GIT] ${data.message}`, 'system');
            showToast('Git push completed!', 'success');
        } else {
            const err = await response.text();
            throw new Error(err || 'Git push rejected.');
        }
    } catch (e) {
        writeLog(`[ERROR] Push failed: ${e.message}`, 'error');
        showToast('Failed to push documentation.', 'error');
    }

    terminalPushBtn.disabled = false;
    terminalPushBtn.innerText = 'git push origin documentation 🚀';
}

function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

// --- Micro Markdown Parser ---
function renderMarkdown(md) {
    if (!md) return '';
    
    let html = md
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    
    // Headers
    html = html.replace(/^# (.*?)$/gm, '<h1 class="md-h1">$1</h1>');
    html = html.replace(/^## (.*?)$/gm, '<h2 class="md-h2">$1</h2>');
    html = html.replace(/^### (.*?)$/gm, '<h3 class="md-h3">$1</h3>');
    
    // Code blocks
    html = html.replace(/```([\s\S]*?)```/g, '<pre class="md-code-block"><code>$1</code></pre>');
    
    // Inline code
    html = html.replace(/`([^`]+)`/g, '<code class="md-code-inline">$1</code>');
    
    // Bold
    html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    
    // Bullet lists
    html = html.replace(/^- (.*?)$/gm, '<li class="md-li">$1</li>');
    
    // Split into paragraphs
    let blocks = html.split('\n\n');
    html = blocks.map(block => {
        block = block.trim();
        if (!block) return '';
        if (block.startsWith('<h') || block.startsWith('<pre') || block.startsWith('<li') || block.startsWith('<ul') || block.startsWith('<ol')) {
            return block;
        }
        return `<p class="md-p">${block}</p>`;
    }).join('\n');
    
    return html;
}

// Start Initialization
checkAuthSession();
