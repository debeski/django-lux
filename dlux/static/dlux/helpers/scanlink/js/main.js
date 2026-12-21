// Declared with `var ... || existing` (not `class`/`const`) so that a second
// load/execution of this file — e.g. from a project-level custom_scripts include,
// an AJAX fragment that re-runs it, or a stale/duplicated static copy — reuses the
// existing globals instead of throwing "Identifier 'ScanLinkError' has already
// been declared". The window.* exports at the bottom keep both available globally.
var ScanLinkError = window.ScanLinkError || class ScanLinkError extends Error {
    constructor(message, code = "scan_failed", details = {}) {
        super(message);
        this.name = "ScanLinkError";
        this.code = code;
        this.details = details;
    }
};

// ScanLink 1.0 proves itself to a linked site: `/health?nonce=` answers with an
// HMAC-SHA256 of the origin and the challenge under the token ScanLink handed
// this browser when the operator approved the link. SHA-256 is written out here
// because browsers offer theirs only on HTTPS pages.
var ScanLinkProof = window.ScanLinkProof || (function () {
    const K = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];

    function sha256(bytes) {
        const length = bytes.length;
        const total = (((length + 8) >> 6) + 1) * 64;
        const data = new Uint8Array(total);
        data.set(bytes);
        data[length] = 0x80;
        const bits = length * 8;
        data[total - 4] = (bits >>> 24) & 0xff;
        data[total - 3] = (bits >>> 16) & 0xff;
        data[total - 2] = (bits >>> 8) & 0xff;
        data[total - 1] = bits & 0xff;
        data[total - 5] = Math.floor(bits / 0x100000000) & 0xff;
        const h = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
        const w = new Array(64);
        for (let offset = 0; offset < total; offset += 64) {
            for (let i = 0; i < 16; i++) {
                const j = offset + i * 4;
                w[i] = (data[j] << 24) | (data[j + 1] << 16) | (data[j + 2] << 8) | data[j + 3];
            }
            for (let i = 16; i < 64; i++) {
                const x = w[i - 15], y = w[i - 2];
                const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
                const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
                w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
            }
            let [a, b, c, d, e, f, g, k] = h;
            for (let i = 0; i < 64; i++) {
                const t1 = (k + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7)))
                    + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
                const t2 = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10)))
                    + ((a & b) ^ (a & c) ^ (b & c))) | 0;
                k = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
            }
            h[0] = (h[0] + a) | 0; h[1] = (h[1] + b) | 0; h[2] = (h[2] + c) | 0; h[3] = (h[3] + d) | 0;
            h[4] = (h[4] + e) | 0; h[5] = (h[5] + f) | 0; h[6] = (h[6] + g) | 0; h[7] = (h[7] + k) | 0;
        }
        const out = new Uint8Array(32);
        h.forEach((value, i) => {
            out[i * 4] = (value >>> 24) & 0xff; out[i * 4 + 1] = (value >>> 16) & 0xff;
            out[i * 4 + 2] = (value >>> 8) & 0xff; out[i * 4 + 3] = value & 0xff;
        });
        return out;
    }

    function hexToBytes(hex) {
        const bytes = new Uint8Array(hex.length / 2);
        for (let i = 0; i < bytes.length; i++) bytes[i] = parseInt(hex.substr(i * 2, 2), 16);
        return bytes;
    }

    function bytesToHex(bytes) {
        return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    }

    function hmacHex(keyHex, message) {
        let key = hexToBytes(keyHex);
        if (key.length > 64) key = sha256(key);
        const inner = new Uint8Array(64), outer = new Uint8Array(64);
        for (let i = 0; i < 64; i++) {
            inner[i] = (key[i] || 0) ^ 0x36;
            outer[i] = (key[i] || 0) ^ 0x5c;
        }
        const text = new TextEncoder().encode(message);
        const innerData = new Uint8Array(64 + text.length);
        innerData.set(inner); innerData.set(text, 64);
        const innerHash = sha256(innerData);
        const outerData = new Uint8Array(96);
        outerData.set(outer); outerData.set(innerHash, 64);
        return bytesToHex(sha256(outerData));
    }

    function nonce() {
        const bytes = new Uint8Array(32);
        (window.crypto || globalThis.crypto).getRandomValues(bytes);
        return bytesToHex(bytes);
    }

    return { hmacHex, nonce, sha256Hex: (text) => bytesToHex(sha256(new TextEncoder().encode(text))) };
}());

var ScanLink = window.ScanLink || class ScanLink {
    constructor(options = {}) {
        this.httpUrl = options.httpUrl || "http://localhost:5000";
        this.httpsUrl = options.httpsUrl || "https://localhost:5443";
        this.protocol = options.protocol || "scanlink";
        this.healthTimeoutMs = options.healthTimeoutMs || 3000;
        // Every other request has a deadline too, so a frozen or stalled helper
        // ends the wait instead of keeping the page busy for as long as it hangs.
        this.statusTimeoutMs = options.statusTimeoutMs || 10000;
        this.resultTimeoutMs = options.resultTimeoutMs || 60000;
        this.submitTimeoutMs = options.submitTimeoutMs || 15000;
        // POST /link waits up to two minutes for the operator's answer.
        this.linkTimeoutMs = options.linkTimeoutMs || 135000;
        this.stallWindowMs = options.stallWindowMs || 30000;
        this.connectionError = null;

        this.onStatus = options.onStatus || (() => {});
        this.onPageScanned = options.onPageScanned || (() => {});
        this.onComplete = options.onComplete || (() => {});
        this.onError = options.onError || (() => {});
        this.onConnectionChange = options.onConnectionChange || (() => {});

        this.currentJobId = null;
        this.preferredUrl = options.baseUrl || null;
        this.tokenKey = options.tokenKey || "dlux.scanlink.token";
    }

    // The token ScanLink gave this browser for this site, or "" (storage may be off).
    get token() {
        try {
            const value = window.localStorage.getItem(this.tokenKey) || "";
            return /^[0-9a-f]{64}$/.test(value) ? value : "";
        } catch (error) {
            return "";
        }
    }

    set token(value) {
        try {
            if (value) window.localStorage.setItem(this.tokenKey, value);
            else window.localStorage.removeItem(this.tokenKey);
        } catch (error) {
            // Without storage this browser keeps today's checks.
        }
    }

    get baseUrl() {
        return this.preferredUrl || this.httpsUrl || this.httpUrl;
    }

    async connect() {
        return this.checkHealth(true);
    }

    disconnect() {
        return undefined;
    }

    async checkHealth(force = false) {
        const candidates = this._candidateUrls(force);
        let unverified = null;

        for (const baseUrl of candidates) {
            try {
                const health = await this._healthAt(baseUrl);
                if (!health) continue;
                if (health.unverified) {
                    // Something answers, but cannot prove it is the ScanLink this
                    // browser linked: try the other transport, then say so. Its
                    // address is kept for a deliberate link() from the Options card.
                    if (!unverified) this._setPreferredUrl(baseUrl);
                    unverified = unverified || health.unverified;
                    continue;
                }
                this._setPreferredUrl(baseUrl);
                this.connectionError = null;
                this.onConnectionChange(true);
                return health;
            } catch (error) {
                if (error instanceof ScanLinkError && error.code === "origin_not_allowed") {
                    // ScanLink answered, but this website is not linked: link() can fix that.
                    this._setPreferredUrl(baseUrl);
                    this.connectionError = error;
                    this.onConnectionChange(false);
                    return null;
                }
                continue;
            }
        }

        this.connectionError = unverified || this._connectionFailure();
        this.onConnectionChange(false);
        return null;
    }

    async _healthAt(baseUrl) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), this.healthTimeoutMs);
        let challenge = "";
        try {
            challenge = ScanLinkProof.nonce();
        } catch (error) {
            // No random source: no challenge, so a browser with a token refuses the answer.
        }
        try {
            const response = await fetch(challenge ? `${baseUrl}/health?nonce=${challenge}` : `${baseUrl}/health`, {
                method: "GET", mode: "cors", signal: controller.signal, cache: "no-store",
            });
            // Read the body before clearing the timeout, including stalled responses.
            if (response.status === 403) {
                const refusal = await this._responseToError(response, "ScanLink refused this website.");
                if (refusal.code === "origin_not_allowed") throw refusal;
                return null;
            }
            if (!response.ok) return null;
            const health = await response.json();
            // Anything else answering on the port is not ScanLink.
            if (!health || typeof health !== "object" || health.status !== "ok") return null;
            return this._verified(health, challenge);
        } finally {
            clearTimeout(timer);
        }
    }

    // A browser that holds a token accepts only an answer proven with it. One
    // without a token keeps today's checks (ScanLink 0.8 sends none); a linked
    // ScanLink that could give one is marked, so linking can ask for it.
    _verified(health, challenge) {
        const token = this.token;
        const link = health.link && typeof health.link === "object" ? health.link : {};
        if (token) {
            const expected = challenge ? ScanLinkProof.hmacHex(token, `${window.location.origin}\n${challenge}`) : "";
            if (health.token_supported !== true || !expected || link.proof !== expected) {
                return { unverified: new ScanLinkError(
                    "The program answering on this computer could not prove it is the ScanLink this site linked.",
                    "helper_unverified",
                ) };
            }
            return { ...health, verified: true };
        }
        return { ...health, verified: false, tokenMissing: health.token_supported === true && link.linked === true };
    }

    _stalled() {
        return new ScanLinkError("ScanLink stopped answering.", "helper_stalled");
    }

    // Runs `work(signal)` under a deadline: the request is aborted and the call
    // rejects with `helper_stalled` once `timeoutMs` passes, body read included.
    _timed(timeoutMs, work) {
        const controller = new AbortController();
        let timer = null;
        const deadline = new Promise((resolve, reject) => {
            timer = setTimeout(() => {
                reject(this._stalled());
                controller.abort();
            }, Math.max(1, timeoutMs));
        });
        return Promise.race([work(controller.signal), deadline]).finally(() => clearTimeout(timer));
    }

    _connectionFailure(cause) {
        if (window.isSecureContext === false) {
            return new ScanLinkError("Open this application using its secure address, or contact your support team to enable scanning.", "insecure_origin", { cause });
        }
        return new ScanLinkError("Start ScanLink on this computer and try again. If your browser asks to connect to this computer, choose Allow.", "helper_unavailable", { cause });
    }

    async startScan(options = {}) {
        const payload = {};
        if (options.docId) payload.doc_id = options.docId;
        if (options.callbackUrl) payload.callback_url = options.callbackUrl;
        if (options.metadata && typeof options.metadata === "object") payload.metadata = options.metadata;

        try {
            // Re-negotiate every scan so a lost transport is reported before the single POST.
            if (!await this.checkHealth()) {
                throw this.connectionError;
            }
            let data;
            try {
                data = await this._timed(this.submitTimeoutMs, async (signal) => {
                    const response = await this._fetchResponse("/scan", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload),
                        mode: "cors",
                        signal,
                    });
                    if (!response.ok) {
                        throw await this._responseToError(response, "Failed to start scan.");
                    }
                    let body;
                    try {
                        body = await response.json();
                    } catch (error) {
                        throw this._uncertainRequest(error);
                    }
                    if (!body || !body.job_id) throw this._uncertainRequest(new Error("Missing scan job ID"));
                    return body;
                });
            } catch (error) {
                // A stalled answer may still have started the scan.
                if (error && error.code === "helper_stalled") throw this._uncertainRequest(error);
                throw error;
            }
            this.currentJobId = data.job_id;
            this.onStatus(data);
            return data;
        } catch (error) {
            const normalized = this._normalizeError(error, "Failed to start scan.");
            this.onError(normalized);
            throw normalized;
        }
    }

    async getStatus(jobId, timeoutMs = this.statusTimeoutMs) {
        return this._timed(timeoutMs, async (signal) => {
            const response = await this._fetchResponse(`/scan/${jobId}`, {
                method: "GET",
                mode: "cors",
                signal,
            });

            if (!response.ok) {
                throw await this._responseToError(response, "Failed to get scan status.");
            }

            return response.json();
        });
    }

    async waitForResult(jobId, options = {}) {
        const pollIntervalMs = options.pollIntervalMs || 1000;
        const timeoutMs = options.timeoutMs || 10 * 60 * 1000;
        const deadline = Date.now() + timeoutMs;
        let previousPageCount = 0;
        let lastSignature = null;
        let lastAnswer = Date.now();

        while (Date.now() < deadline) {
            let status;
            try {
                status = await this.getStatus(jobId, Math.min(this.statusTimeoutMs, deadline - Date.now()));
                lastAnswer = Date.now();
            } catch (error) {
                // One slow answer is retried; a helper silent for the whole stall
                // window, or past the scan's deadline, ends the wait.
                if (error && error.code === "helper_stalled" && Date.now() < deadline
                    && Date.now() - lastAnswer < this.stallWindowMs) {
                    await this._sleep(Math.min(pollIntervalMs, Math.max(0, deadline - Date.now())));
                    continue;
                }
                if (error && error.code === "helper_stalled" && Date.now() >= deadline) break;
                const normalized = this._normalizeError(error, "Failed while waiting for scan result.");
                this.onError(normalized);
                throw normalized;
            }

            const signature = JSON.stringify([
                status.status,
                status.page_count || 0,
                status.error && status.error.code,
            ]);

            if (signature !== lastSignature) {
                lastSignature = signature;
                this.currentJobId = status.job_id;
                this.onStatus(status);

                if (status.status === "page_scanned" && (status.page_count || 0) !== previousPageCount) {
                    previousPageCount = status.page_count || 0;
                    this.onPageScanned(previousPageCount);
                }
            }

            if (status.status === "completed") {
                let blob;
                try {
                    blob = await this.getResult(jobId, Math.max(1000, Math.min(this.resultTimeoutMs, deadline - Date.now())));
                } catch (error) {
                    const normalized = this._normalizeError(error, "Failed to download the scanned PDF.");
                    this.onError(normalized);
                    throw normalized;
                }
                this.onComplete(jobId, status.page_count || 0);
                return blob;
            }

            if (["failed", "cancelled", "timed_out"].includes(status.status)) {
                const error = this._errorFromJob(status);
                this.onError(error);
                throw error;
            }

            await this._sleep(Math.min(pollIntervalMs, Math.max(0, deadline - Date.now())));
        }

        const timeoutError = new ScanLinkError("The scan timed out while waiting for a result.", "scan_timeout");
        this.onError(timeoutError);
        throw timeoutError;
    }

    async getResult(jobId, timeoutMs = this.resultTimeoutMs) {
        const blob = await this._timed(timeoutMs, async (signal) => {
            const response = await this._fetchResponse(`/scan/${jobId}/result`, {
                method: "GET",
                mode: "cors",
                signal,
            });

            if (!response.ok) {
                throw await this._responseToError(response, "Failed to download the scanned PDF.");
            }

            return response.blob();
        });
        // Only a PDF becomes the field's file, whatever answered on the port.
        if (!blob || typeof blob.slice !== "function" || await blob.slice(0, 5).text() !== "%PDF-") {
            throw new ScanLinkError("ScanLink did not return a PDF.", "invalid_result");
        }
        return blob;
    }

    async downloadResult(jobId, filename = null) {
        const blob = await this.getResult(jobId);
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename || `scan_${jobId}.pdf`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);
    }

    openDeepLink(options = {}) {
        const { docId, callbackUrl, action = "scan" } = options;
        let url = `${this.protocol}://${action}`;
        const params = new URLSearchParams();

        if (docId) params.append("docId", docId);
        if (callbackUrl) params.append("callback", callbackUrl);

        if (params.toString()) {
            url += `?${params.toString()}`;
        }

        window.location.href = url;
    }

    async link(sites = []) {
        // Resolves once the operator approves in ScanLink's own window (or at once
        // for a website that is already linked); rejects with link_declined,
        // link_pending or link_timeout otherwise.
        if (!this.preferredUrl) await this.checkHealth(true);
        return this._timed(this.linkTimeoutMs, async (signal) => {
            let response;
            try {
                response = await this._fetchResponse("/link", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ sites, token: true }),
                    mode: "cors",
                    signal,
                });
            } catch (error) {
                throw this._connectionFailure(error);
            }
            if (!response.ok) {
                throw await this._responseToError(response, "ScanLink did not link this website.");
            }
            const result = await response.json();
            // An approved link from ScanLink 1.0 carries this site's token; one
            // from 0.8 carries none, and this browser goes back to today's checks.
            if (result && result.linked === true) {
                const token = typeof result.token === "string" && /^[0-9a-f]{64}$/.test(result.token) ? result.token : "";
                if (token || result.prompted === true) this.token = token;
            }
            return result;
        });
    }

    _uncertainRequest(cause) {
        return new ScanLinkError("The scan request lost its connection. Check ScanLink before starting another scan.", "scan_request_uncertain", { cause });
    }

    async _fetchResponse(path, options = {}) {
        const readOnly = ["GET", "HEAD"].includes((options.method || "GET").toUpperCase());
        const urls = this._candidateUrls(false);
        const candidates = readOnly ? urls : urls.slice(0, 1);
        let lastError = null;

        for (const baseUrl of candidates) {
            if (options.signal && options.signal.aborted) break;
            try {
                const response = await fetch(`${baseUrl}${path}`, options);
                this._setPreferredUrl(baseUrl);
                this.onConnectionChange(true);
                return response;
            } catch (error) {
                lastError = error;
            }
        }
        if (options.signal && options.signal.aborted) throw this._stalled();

        this.onConnectionChange(false);
        this.connectionError = readOnly ? this._connectionFailure(lastError) : this._uncertainRequest(lastError);
        throw this.connectionError;
    }

    _candidateUrls(force = false) {
        if (force || !this.preferredUrl) {
            return [this.httpsUrl, this.httpUrl].filter(Boolean);
        }

        const fallback = this.preferredUrl === this.httpsUrl ? this.httpUrl : this.httpsUrl;
        return [this.preferredUrl, fallback].filter(Boolean);
    }

    _setPreferredUrl(baseUrl) {
        if (baseUrl === this.httpUrl && this.httpsUrl && this.preferredUrl !== baseUrl && typeof console !== "undefined") {
            // Plain HTTP on localhost has no per-user identity: on a shared
            // computer another user's process could answer on the port.
            console.warn("ScanLink answered over HTTP; HTTPS (localhost:5443) was not available.");
        }
        this.preferredUrl = baseUrl;
    }

    async _responseToError(response, fallbackMessage) {
        let payload = null;
        try {
            payload = await response.json();
        } catch (error) {
            payload = null;
        }

        if (payload && payload.error) {
            return new ScanLinkError(
                payload.error.message || fallbackMessage,
                payload.error.code || "scan_failed",
                payload.error
            );
        }

        return new ScanLinkError(`${fallbackMessage} HTTP ${response.status}.`, "scan_failed", {
            status: response.status,
        });
    }

    _errorFromJob(job) {
        if (job && job.error) {
            return new ScanLinkError(
                job.error.message || "The scan could not be completed.",
                job.error.code || job.status || "scan_failed",
                job.error
            );
        }

        return new ScanLinkError(
            "The scan could not be completed.",
            job && job.status ? job.status : "scan_failed"
        );
    }

    _normalizeError(error, fallbackMessage) {
        if (error instanceof ScanLinkError) {
            return error;
        }

        return new ScanLinkError(
            error && error.message ? error.message : fallbackMessage,
            error && error.code ? error.code : "scan_failed"
        );
    }

    _sleep(delayMs) {
        return new Promise((resolve) => {
            window.setTimeout(resolve, delayMs);
        });
    }
};

window.ScanLink = ScanLink;
window.ScanLinkError = ScanLinkError;
window.ScanLinkProof = ScanLinkProof;

if (typeof module !== "undefined" && module.exports) {
    module.exports = { ScanLink, ScanLinkError, ScanLinkProof };
}
