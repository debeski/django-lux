/**
 * DjangoLux captcha: finds the number behind the page's challenge.
 *
 * Each `[data-dlux-captcha]` box carries a salt, the SHA-256 of the salt followed
 * by a secret number, and the largest number to try (`dlux/auth/captcha.py`).
 * The script tries numbers in short slices so the page stays responsive, then
 * puts the answer in the form. A submit before that waits and sends the form
 * once the answer is in.
 *
 * SHA-256 is written out here because browsers offer their own only on HTTPS
 * pages, and many stacks run on plain HTTP.
 */
(function () {
    'use strict';

    if (window.__dluxCaptcha) return;
    window.__dluxCaptcha = true;

    var SLICE_MS = 12;
    var K = new Uint32Array([
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
    ]);
    var W = new Int32Array(64);
    var H = new Int32Array(8);

    // Hash `length` bytes of `bytes` (a buffer with room for padding) into H.
    function sha256(bytes, length) {
        var blocks = ((length + 8) >> 6) + 1;
        var total = blocks * 64;
        bytes[length] = 0x80;
        for (var p = length + 1; p < total - 8; p++) bytes[p] = 0;
        var bits = length * 8;
        bytes[total - 8] = 0; bytes[total - 7] = 0; bytes[total - 6] = 0; bytes[total - 5] = 0;
        bytes[total - 4] = (bits >>> 24) & 0xff;
        bytes[total - 3] = (bits >>> 16) & 0xff;
        bytes[total - 2] = (bits >>> 8) & 0xff;
        bytes[total - 1] = bits & 0xff;
        var h0 = 0x6a09e667, h1 = 0xbb67ae85 | 0, h2 = 0x3c6ef372, h3 = 0xa54ff53a | 0;
        var h4 = 0x510e527f, h5 = 0x9b05688c | 0, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
        for (var offset = 0; offset < total; offset += 64) {
            var i;
            for (i = 0; i < 16; i++) {
                var j = offset + i * 4;
                W[i] = (bytes[j] << 24) | (bytes[j + 1] << 16) | (bytes[j + 2] << 8) | bytes[j + 3];
            }
            for (i = 16; i < 64; i++) {
                var x = W[i - 15], y = W[i - 2];
                var s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
                var s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
                W[i] = (W[i - 16] + s0 + W[i - 7] + s1) | 0;
            }
            var a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
            for (i = 0; i < 64; i++) {
                var S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
                var t1 = (h + S1 + ((e & f) ^ (~e & g)) + K[i] + W[i]) | 0;
                var S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
                var t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
                h = g; g = f; f = e; e = (d + t1) | 0;
                d = c; c = b; b = a; a = (t1 + t2) | 0;
            }
            h0 = (h0 + a) | 0; h1 = (h1 + b) | 0; h2 = (h2 + c) | 0; h3 = (h3 + d) | 0;
            h4 = (h4 + e) | 0; h5 = (h5 + f) | 0; h6 = (h6 + g) | 0; h7 = (h7 + h) | 0;
        }
        H[0] = h0; H[1] = h1; H[2] = h2; H[3] = h3; H[4] = h4; H[5] = h5; H[6] = h6; H[7] = h7;
    }

    function wordsOf(hex) {
        var words = new Int32Array(8);
        for (var i = 0; i < 8; i++) words[i] = parseInt(hex.substr(i * 8, 8), 16) | 0;
        return words;
    }

    function asciiBytes(text) {
        var bytes = [];
        for (var i = 0; i < text.length; i++) {
            var code = text.charCodeAt(i);
            if (code > 0x7f) return null;
            bytes.push(code);
        }
        return bytes;
    }

    // Try numbers from `start` for one slice; returns the answer, -1 when done
    // without one, or the next number to try.
    function solveSlice(job) {
        var deadline = Date.now() + SLICE_MS;
        var bytes = job.bytes, base = job.saltLength, target = job.target;
        var digits = job.digits;
        for (var n = job.next; n < job.max; n++) {
            var count = 0, value = n;
            do { digits[count++] = 48 + (value % 10); value = (value / 10) | 0; } while (value > 0);
            for (var k = 0; k < count; k++) bytes[base + k] = digits[count - 1 - k];
            sha256(bytes, base + count);
            if (H[0] === target[0] && H[1] === target[1] && H[2] === target[2] && H[3] === target[3]
                && H[4] === target[4] && H[5] === target[5] && H[6] === target[6] && H[7] === target[7]) {
                return { answer: n };
            }
            if ((n & 1023) === 1023 && Date.now() >= deadline) return { next: n + 1 };
        }
        return { answer: -1 };
    }

    function setStatus(box, state) {
        box.setAttribute('data-state', state);
        var status = box.querySelector('[data-dlux-captcha-status]');
        var text = box.getAttribute('data-text-' + state);
        if (status && text) status.textContent = text;
    }

    function start(box) {
        var form = box.closest('form');
        var answerInput = box.querySelector('[data-dlux-captcha-answer]');
        var salt = asciiBytes(box.getAttribute('data-salt') || '');
        var challenge = box.getAttribute('data-challenge') || '';
        var max = parseInt(box.getAttribute('data-max') || '0', 10);
        if (!form || !answerInput || !salt || challenge.length !== 64 || !(max > 0)) {
            setStatus(box, 'failed');
            return;
        }
        var bytes = new Uint8Array(192);
        for (var i = 0; i < salt.length; i++) bytes[i] = salt[i];
        var job = {
            bytes: bytes, saltLength: salt.length, target: wordsOf(challenge),
            digits: new Uint8Array(12), next: 0, max: max
        };
        var state = { done: false, pending: null };
        form.__dluxCaptcha = state;
        setStatus(box, 'working');

        function step() {
            var result = solveSlice(job);
            if (result.next !== undefined) {
                job.next = result.next;
                window.setTimeout(step, 0);
                return;
            }
            if (result.answer < 0) {
                setStatus(box, 'failed');
                return;
            }
            answerInput.value = String(result.answer);
            state.done = true;
            setStatus(box, 'done');
            if (state.pending) {
                var submitter = state.pending;
                state.pending = null;
                if (typeof form.requestSubmit === 'function') {
                    form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
                } else {
                    form.submit();
                }
            }
        }
        window.setTimeout(step, 0);
    }

    // Capture phase on the document runs before every other submit handler, so
    // the double-submit guard and the button spinner see only the real submit.
    document.addEventListener('submit', function (event) {
        var form = event.target;
        var state = form && form.__dluxCaptcha;
        if (!state || state.done) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        state.pending = event.submitter || true;
        var box = form.querySelector('[data-dlux-captcha]');
        if (box && box.getAttribute('data-state') === 'working') setStatus(box, 'waiting');
    }, true);

    function init() {
        document.querySelectorAll('[data-dlux-captcha]').forEach(start);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
}());
