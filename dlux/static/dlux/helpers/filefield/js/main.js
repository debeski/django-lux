(function () {
    // Below this a photo is quick to send, whatever its size in pixels.
    const SMALL_ENOUGH = 300 * 1024;
    const PHOTO_QUALITY = 0.9;
    const PREVIEW_HEIGHT = 160;
    // The camera's note and the colour profile come before the picture, and take less than this.
    const HEADER_SIZE = 512 * 1024;
    // Two pixels side by side, marked as taken on the side: upright they are one wide and two high.
    const SIDEWAYS_JPEG = "/9j/4AAQSkZJRgABAQAAAQABAAD/4QAiRXhpZgAATU0AKgAAAAgAAQESAAMAAAABAAYAAAAAAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wAALCAABAAIBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AN//Z";
    let shrinksPhotos = null;

    /** Is what was drawn on a canvas what is read back? A browser that hides its fingerprint answers with noise. */
    function canvasIsHonest() {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 8;
        const context = canvas.getContext("2d");
        const colour = [40, 120, 200, 255];
        context.fillStyle = "rgb(40, 120, 200)";
        context.fillRect(0, 0, 8, 8);
        return context.getImageData(0, 0, 8, 8).data.every((value, index) => Math.abs(value - colour[index % 4]) <= 8);
    }

    /** Does this browser turn a photo the way it was held and give it back? If not, the server does the work. */
    function browserShrinksPhotos() {
        if (!shrinksPhotos) {
            const bytes = Uint8Array.from(atob(SIDEWAYS_JPEG), (character) => character.charCodeAt(0));
            shrinksPhotos = createImageBitmap(new Blob([bytes], { type: "image/jpeg" }), { imageOrientation: "from-image" })
                .then((bitmap) => bitmap.height === 2 && canvasIsHonest())
                .catch(() => false);
        }
        return shrinksPhotos;
    }

    /** The print size in the camera's note that starts at `start`, or null. The server reads the same. */
    function noteDensity(view, start) {
        try {
            const little = view.getUint16(start) === 0x4949;
            const at = start + view.getUint32(start + 4, little);
            let dots = 0;
            let unit = 1;
            for (let entry = at + 2; entry < at + 2 + 12 * view.getUint16(at, little); entry += 12) {
                const tag = view.getUint16(entry, little);
                if (tag === 0x011a) {
                    const value = start + view.getUint32(entry + 8, little);
                    dots = view.getUint32(value, little) / view.getUint32(value + 4, little);
                }
                if (tag === 0x0128 && view.getUint16(entry + 8, little) === 3) unit = 2;
            }
            return dots <= 65535 ? { unit, across: dots, down: dots } : null;
        } catch {
            return null;
        }
    }

    /**
     * What the header of a JPEG says, or null when `file` is none: a browser goes by the name,
     * and a logo.jpg may be a see-through PNG.
     */
    async function jpegFacts(file) {
        const bytes = new Uint8Array(await file.slice(0, HEADER_SIZE).arrayBuffer());
        const view = new DataView(bytes.buffer);
        const facts = { colours: 0, across: 0, down: 0, unit: 0, wide: false };
        let note = null;
        let profile = "";
        let at = 2;
        if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return null;
        while (at + 10 < bytes.length && bytes[at] === 0xff) {
            const marker = bytes[at + 1];
            const end = at + 2 + view.getUint16(at + 2);
            const name = String.fromCharCode(...bytes.subarray(at + 4, at + 15));
            if (marker === 0xe0 && name.startsWith("JFIF\0")) {
                facts.unit = bytes[at + 11];
                facts.across = view.getUint16(at + 12);
                facts.down = view.getUint16(at + 14);
            } else if (marker === 0xe1 && name.startsWith("Exif\0")) {
                note ||= noteDensity(view, at + 10);
            } else if (marker === 0xe2 && name === "ICC_PROFILE") {
                profile += new TextDecoder("latin1").decode(bytes.subarray(at + 18, end));
            } else if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
                facts.colours = bytes[at + 9];
                if (!facts.unit && note) Object.assign(facts, note);
                // Its own name is in every profile, with a zero between the letters in newer ones.
                // "Display P3 Gamut with sRGB Transfer" is a wide one.
                facts.wide = Boolean(profile) && !/sRGB(?! Transfer)/.test(profile.replaceAll("\0", ""));
                return facts;
            }
            at = end;
        }
        return null;
    }

    /** `blob`, a JPEG of this browser, with the number of dots per inch or centimetre in its header. */
    async function withDensity(blob, unit, dots) {
        const head = new DataView(await blob.slice(0, 6).arrayBuffer());
        const rest = head.getUint16(2) === 0xffe0 ? 4 + head.getUint16(4) : 2;
        const header = [0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1,
            unit, dots >> 8, dots & 255, dots >> 8, dots & 255, 0, 0];
        return new Blob([new Uint8Array(header), blob.slice(rest)], { type: blob.type });
    }

    function drawn(bitmap, scale, colorSpace = "srgb") {
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(bitmap.width * scale));
        canvas.height = Math.max(1, Math.round(bitmap.height * scale));
        const context = canvas.getContext("2d", { colorSpace });
        context.imageSmoothingQuality = "high";
        context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        bitmap.close();
        return canvas;
    }

    /**
     * A photo no longer than `edge` pixels, to spare a phone sending megabytes. It is only a
     * shortcut: the server cleans every picture, so whatever cannot be shrunk is returned as it
     * came. Only JPEG, the camera's format: the others may be see-through or animated.
     */
    window.dluxShrinkPhoto = async function (file, edge) {
        try {
            if (!(edge > 0) || !file || file.type !== "image/jpeg" || file.size <= SMALL_ENOUGH) return file;
            if (!window.createImageBitmap || !(await browserShrinksPhotos())) return file;
            const facts = await jpegFacts(file);
            // Four colours are for a printer, and a canvas has none of them.
            if (!facts || facts.colours > 3 || (facts.unit && facts.across !== facts.down)) return file;
            const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
            const scale = edge / Math.max(bitmap.width, bitmap.height);
            if (scale >= 1) {
                bitmap.close();
                return file;
            }
            const canvas = drawn(bitmap, scale, facts.wide ? "display-p3" : "srgb");
            let blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", PHOTO_QUALITY));
            if (!blob || blob.size >= file.size) return file;
            // It prints as large as before.
            const dots = Math.round(facts.across * scale);
            if (facts.unit && dots) blob = await withDensity(blob, facts.unit, dots);
            return new File([blob], file.name, { type: "image/jpeg", lastModified: file.lastModified });
        } catch {
            return file;
        }
    };

    /** Put `files` into a file input. False where the browser does not allow it. */
    function setFiles(input, files) {
        try {
            const transfer = new DataTransfer();
            Array.from(files).forEach((file) => transfer.items.add(file));
            input.files = transfer.files;
            return true;
        } catch {
            return false;
        }
    }

    /** Shrink the photos chosen in `input`, in place, unless others are chosen meanwhile. */
    window.dluxShrinkChosenPhotos = async function (input) {
        const chosen = Array.from(input.files || []);
        const edge = Number(input.dataset.dluxPictureEdge || 0);
        const sent = [];
        // One after the other: ten decoded photos at once are too much for a phone.
        for (const file of chosen) sent.push(await window.dluxShrinkPhoto(file, edge));
        const same = input.files.length === chosen.length && chosen.every((file, index) => input.files[index] === file);
        if (same && sent.some((file, index) => file !== chosen[index])) setFiles(input, sent);
    };

    function showPicture(widget, picture) {
        const holder = widget.querySelector("[data-dlux-file-icon]");
        if (!holder) return;
        holder.querySelectorAll("img, canvas").forEach((old) => old.remove());
        if (picture) holder.appendChild(picture);
        holder.classList.toggle("has-picture", Boolean(picture));
    }

    // Not an SVG: one without a size of its own would be drawn as an empty dot.
    const isPictureName = (name) => /\.(avif|bmp|gif|ico|jpe?g|png|webp)$/i.test(name || "");

    /** What the card can show: the chosen file, or the address of the stored picture. */
    function shownPicture(widget, state, input) {
        if (state.mode === "initial") {
            const address = (state.url || "").split(/[?#]/)[0];
            return isPictureName(state.name) || isPictureName(address) ? state.url : "";
        }
        // An asset picker uploads the file at once and then shows the stored one.
        return state.mode === "selected" && !widget.hasAttribute("data-asset-picker") ? input.files[0] : "";
    }

    /** The picture in place of the file icon. The icon stays when it cannot be drawn. */
    function syncPicture(widget, state) {
        const input = widget.querySelector('[data-dlux-file-input="true"]');
        if (!input || input.dataset.dluxPictureEdge === undefined) return;
        const shown = shownPicture(widget, state, input);
        if (widget.dluxShownPicture === shown) return;
        widget.dluxShownPicture = shown;
        showPicture(widget, null);
        const show = (picture) => { if (widget.dluxShownPicture === shown) showPicture(widget, picture); };

        if (typeof shown === "string") {
            if (!shown) return;
            const image = document.createElement("img");
            image.alt = "";
            image.addEventListener("load", () => show(image));
            image.src = shown;
            return;
        }
        if (!window.createImageBitmap) return;
        // Drawn on a canvas: a blob: address would need a word in the page's security policy.
        createImageBitmap(shown, { imageOrientation: "from-image" }).then((bitmap) => {
            const canvas = drawn(bitmap, Math.min(1, PREVIEW_HEIGHT / bitmap.height));
            canvas.setAttribute("aria-hidden", "true");
            show(canvas);
        }).catch(() => {});
    }

    function fileFieldIcon(name) {
        const lower = (name || "").toLowerCase();
        if (lower.endsWith(".pdf")) return "bi bi-file-earmark-pdf-fill";
        if (/\.(png|jpe?g|gif|webp|svg)$/i.test(lower)) return "bi bi-file-earmark-image-fill";
        if (/\.(doc|docx|odt|rtf)$/i.test(lower)) return "bi bi-file-earmark-richtext-fill";
        if (/\.(xls|xlsx|csv)$/i.test(lower)) return "bi bi-file-earmark-spreadsheet-fill";
        return "bi bi-file-earmark-fill";
    }

    function fileFieldState(widget) {
        const input = widget.querySelector('[data-dlux-file-input="true"]');
        const clearCheckbox = widget.querySelector(".dlux-file-clear-checkbox");
        const initialName = widget.dataset.initialName || "";
        const initialUrl = widget.dataset.initialUrl || "";
        const initialIcon = widget.dataset.initialIcon || fileFieldIcon(initialName);

        if (input && input.files && input.files.length) {
            const file = input.files[0];
            return {
                mode: "selected",
                name: file.name,
                meta: widget.dataset.selectedMeta || "Ready to save with this form.",
                icon: fileFieldIcon(file.name),
                url: "",
                showClear: true,
            };
        }
        if (initialName && !(clearCheckbox && clearCheckbox.checked)) {
            return {
                mode: "initial",
                name: initialName,
                meta: widget.dataset.currentMeta || "Current file on this record.",
                icon: initialIcon,
                url: initialUrl,
                showClear: !!clearCheckbox,
            };
        }
        return {
            mode: "empty",
            name: widget.dataset.emptyTitle || "No file selected",
            meta: widget.dataset.emptyMeta || "Drop a file here or use the actions.",
            icon: "bi bi-file-earmark-arrow-up-fill",
            url: "",
            showClear: false,
        };
    }

    /** `preparing`: the chosen photo is still being shrunk, so there is no picture to show. */
    function syncFileFieldWidget(widget, preparing = false) {
        const state = fileFieldState(widget);
        const icon = widget.querySelector("[data-dlux-file-icon] i");
        const name = widget.querySelector("[data-dlux-file-name]");
        const meta = widget.querySelector("[data-dlux-file-meta]");
        const link = widget.querySelector("[data-dlux-file-link]");
        const clearButton = widget.querySelector("[data-dlux-file-clear]");

        if (icon) icon.className = state.icon;
        if (name) {
            name.textContent = state.name;
            // On a phone a long name is cut.
            name.title = state.mode === "empty" ? "" : state.name;
        }
        if (meta) meta.textContent = state.meta;
        if (link) {
            if (state.url) {
                link.href = state.url;
                link.hidden = false;
            } else {
                link.hidden = true;
                link.removeAttribute("href");
            }
        }
        if (clearButton) clearButton.hidden = !state.showClear;
        widget.classList.toggle("has-file", state.mode !== "empty");
        if (preparing) {
            widget.dluxShownPicture = null;
            showPicture(widget, null);
        } else {
            syncPicture(widget, state);
        }
    }

    /** While `preparing`, a photo over the limit only waits: it is not too large before it has been shrunk. */
    function syncFileFieldValidation(widget, preparing = false) {
        const input = widget.querySelector('[data-dlux-file-input="true"]');
        const feedback = widget.querySelector("[data-dlux-file-client-error]");
        const card = widget.querySelector("[data-dlux-file-drop]");
        if (!input) return true;

        const maxBytes = Number(input.dataset.maxFileBytes || 0);
        const file = input.files && input.files.length ? input.files[0] : null;
        let message = "";
        if (file && Number.isFinite(maxBytes) && maxBytes > 0 && file.size > maxBytes) {
            const limitMb = maxBytes / (1024 * 1024);
            const limitLabel = Number.isInteger(limitMb) ? String(limitMb) : limitMb.toFixed(1);
            const template = widget.dataset.tooLargeTemplate || "File exceeds the maximum allowed size ({limit} MB).";
            message = template.replace("{limit}", limitLabel);
        }
        if (message && preparing) {
            input.setCustomValidity(widget.dataset.preparingText || "The photo is being prepared. Try again in a moment.");
            message = "";
        } else {
            input.setCustomValidity(message);
        }
        widget.classList.toggle("is-invalid", Boolean(message));
        if (card) {
            if (message) card.setAttribute("aria-invalid", "true");
            else card.removeAttribute("aria-invalid");
        }
        if (feedback) {
            feedback.textContent = message;
            feedback.hidden = !message;
            feedback.classList.toggle("d-block", Boolean(message));
        }
        return !message;
    }

    function assignDroppedFiles(input, files) {
        if (!input || !files || !files.length) return;
        // A field for one file would send them all, and the server keeps the last.
        if (setFiles(input, input.multiple ? files : [files[0]])) input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function initFileFieldWidget(widget) {
        if (!widget || widget.dataset.dluxFileReady === "true") return;

        const input = widget.querySelector('[data-dlux-file-input="true"]');
        const drop = widget.querySelector("[data-dlux-file-drop]");
        const uploadButton = widget.querySelector("[data-dlux-file-upload]");
        const libraryButton = widget.querySelector("[data-dlux-file-library]");
        const scanButton = widget.querySelector("[data-dlux-file-scan]");
        const clearButton = widget.querySelector("[data-dlux-file-clear]");
        const clearCheckbox = widget.querySelector(".dlux-file-clear-checkbox");

        if (!input || !drop) return;

        widget.dataset.dluxFileReady = "true";
        let lastPick = 0;

        if (uploadButton) {
            uploadButton.addEventListener("click", function () {
                input.click();
            });
        }

        function runPrimaryAction() {
            if (widget.dataset.dluxFilePrimary === "library" && libraryButton) {
                libraryButton.click();
                return;
            }
            input.click();
        }

        if (scanButton) {
            ["pointerdown", "pointerup", "mousedown", "mouseup", "click", "dblclick"].forEach((eventName) => {
                scanButton.addEventListener(eventName, function (event) {
                    event.preventDefault();
                    event.stopPropagation();
                    if (typeof event.stopImmediatePropagation === "function") {
                        event.stopImmediatePropagation();
                    }
                });
            });
        }

        drop.addEventListener("click", function (event) {
            if (event.target.closest("[data-dlux-file-upload]")) return;
            if (event.target.closest("[data-dlux-file-library]")) return;
            if (event.target.closest("[data-asset-picker-library]")) return;
            if (event.target.closest("[data-dlux-file-scan]")) return;
            if (event.target.closest("[data-dlux-file-clear]")) return;
            if (event.target.closest("[data-dlux-file-link]")) return;
            if (event.target.closest("a, button")) return;
            runPrimaryAction();
        });

        drop.addEventListener("keydown", function (event) {
            // A button or a link inside the card has a job of its own.
            if (event.target !== drop) return;
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                runPrimaryAction();
            }
        });

        ["dragenter", "dragover"].forEach((eventName) => {
            drop.addEventListener(eventName, function (event) {
                event.preventDefault();
                widget.classList.add("is-dragover");
            });
        });

        ["dragleave", "dragend", "drop"].forEach((eventName) => {
            drop.addEventListener(eventName, function (event) {
                event.preventDefault();
                if (eventName === "drop") {
                    assignDroppedFiles(input, event.dataTransfer && event.dataTransfer.files);
                }
                widget.classList.remove("is-dragover");
            });
        });

        input.addEventListener("change", function () {
            if (clearCheckbox && input.files && input.files.length) {
                clearCheckbox.checked = false;
            }
            const shrinks = Number(input.dataset.dluxPictureEdge || 0) > 0 && input.files.length > 0;
            // An asset picker sends the file by itself, and shrinks it there.
            if (!shrinks || widget.hasAttribute("data-asset-picker")) {
                syncFileFieldWidget(widget);
                syncFileFieldValidation(widget, shrinks);
                return;
            }
            syncFileFieldWidget(widget, true);
            syncFileFieldValidation(widget, true);
            const pick = ++lastPick;
            window.dluxShrinkChosenPhotos(input).finally(function () {
                if (pick !== lastPick) return;
                syncFileFieldWidget(widget);
                syncFileFieldValidation(widget);
            });
        });

        if (clearButton) {
            clearButton.addEventListener("click", function () {
                // An asset picker goes back to what it held before.
                if (widget.hasAttribute("data-asset-picker")) return;
                if (input.files && input.files.length) {
                    input.value = "";
                    if (clearCheckbox) clearCheckbox.checked = false;
                } else if (clearCheckbox) {
                    clearCheckbox.checked = true;
                }
                syncFileFieldWidget(widget);
                syncFileFieldValidation(widget);
            });
        }

        syncFileFieldWidget(widget);
        syncFileFieldValidation(widget);
    }

    window.initFileFieldWidgets = function (scope) {
        (scope || document).querySelectorAll("[data-dlux-file-widget]").forEach(initFileFieldWidget);
    };

    function start() {
        window.initFileFieldWidgets(document);
        const observer = new MutationObserver(function (mutations) {
            mutations.forEach(function (mutation) {
                mutation.addedNodes.forEach(function (node) {
                    if (!(node instanceof HTMLElement)) return;
                    if (node.matches("[data-dlux-file-widget]")) initFileFieldWidget(node);
                    if (node.querySelectorAll) {
                        node.querySelectorAll("[data-dlux-file-widget]").forEach(initFileFieldWidget);
                    }
                });
            });
        });
        observer.observe(document.body, { childList: true, subtree: true });
    }
    if (window.DluxDom) window.DluxDom.ready(start);
    else document.addEventListener("DOMContentLoaded", start);
})();
