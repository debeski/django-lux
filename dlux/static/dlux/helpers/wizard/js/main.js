/**
 * Dlux Form Wizard
 * Handles multi-step form navigation within dynamic modals.
 * Detects .wizard-step elements and manages Next/Prev/Submit button visibility.
 * Self-initializing: uses MutationObserver to detect when wizard content is loaded via AJAX.
 */

(function() {
    if (window.__dluxWizardInitialized) return;
    window.__dluxWizardInitialized = true;

    function resolveWizardForm(container) {
        if (!container) {
            return null;
        }
        if (container.matches && container.matches('form')) {
            return container;
        }
        if (container.querySelector) {
            return container.querySelector('form');
        }
        return null;
    }

    function prepareWizardContainer(container) {
        if (typeof window.__dluxPrepareWizardContainer !== 'function') {
            return;
        }
        window.__dluxPrepareWizardContainer(container);
    }

    function controlFor(container, selector) {
        const localControl = container.querySelector(selector);
        if (localControl) {
            return localControl;
        }
        const form = resolveWizardForm(container);
        if (!form || !form.id) {
            return null;
        }
        const escapedId = window.CSS && typeof window.CSS.escape === 'function'
            ? window.CSS.escape(form.id)
            : form.id.replace(/["\\]/g, '\\$&');
        return document.querySelector(`${selector}[form="${escapedId}"]`);
    }

    function initWizard(container) {
        const steps = container.querySelectorAll('.wizard-step');
        if (steps.length < 2) return;

        const btnNext = controlFor(container, '.dlux-btn-next');
        const btnPrev = controlFor(container, '.dlux-btn-prev');
        const btnSubmit = controlFor(container, '.dlux-btn-submit');
        const stepNavItems = Array.from(container.querySelectorAll('[data-dlux-wizard-step-target]'));

        if (!btnNext || !btnPrev || !btnSubmit) return;

        // Prevent double-binding
        if (container.dataset.dluxWizardBound === 'true') return;
        // A System Settings wizard needs its on-demand settings scripts (their
        // container hooks) before it binds.
        const assets = window.DluxAssets;
        if (assets && assets.missing(container).length) {
            assets.ensure(container).catch(() => {}).then(() => initWizard(container));
            return;
        }
        prepareWizardContainer(container);
        container.dataset.dluxWizardBound = 'true';

        let currentStep = 0;
        let resolvedStep = null;
        const wizardForm = resolveWizardForm(container);
        if (typeof window.__dluxGetWizardInitialStep === 'function') {
            const setupStep = window.__dluxGetWizardInitialStep(container);
            if (setupStep !== null && setupStep !== undefined && setupStep !== '') {
                const candidate = Number(setupStep);
                if (Number.isInteger(candidate) && candidate >= 0 && candidate < steps.length) {
                    resolvedStep = candidate;
                }
            }
        }
        if (resolvedStep === null) {
            const initialStepSource = container.dataset.dluxWizardInitialStep || (wizardForm && wizardForm.dataset.dluxWizardInitialStep);
            const candidate = Number(initialStepSource);
            if (Number.isInteger(candidate) && candidate >= 0 && candidate < steps.length) {
                resolvedStep = candidate;
            }
        }
        if (resolvedStep !== null) {
            currentStep = resolvedStep;
        }

        function setButtonVisibility(button, isVisible) {
            if (!button) {
                return;
            }
            button.classList.toggle('d-none', !isVisible);
            button.style.display = isVisible ? '' : 'none';
            button.setAttribute('aria-hidden', isVisible ? 'false' : 'true');
        }

        function syncStepNav(index) {
            stepNavItems.forEach(function(item) {
                const target = Number(item.dataset.dluxWizardStepTarget);
                const isActive = target === index;
                const isComplete = Number.isInteger(target) && target < index;
                item.classList.toggle('is-active', isActive);
                item.classList.toggle('is-complete', isComplete);
                item.setAttribute('aria-current', isActive ? 'step' : 'false');
            });
        }

        function scrollWizardIntoView() {
            // A long step leaves the viewport far down the page. Without this the
            // next step opens already scrolled past its own first options, and the
            // operator has to scroll back up on every Next.
            const reduced = window.matchMedia
                && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            const behavior = reduced ? 'auto' : 'smooth';
            // Inside a dynamic modal the scroller is the modal body, not the window.
            const modalBody = container.closest ? container.closest('.modal-body') : null;
            if (modalBody) {
                modalBody.scrollTo({ top: 0, behavior: behavior });
                return;
            }
            // Below the titlebar, where it stays over the page.
            const covered = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
            const top = container.getBoundingClientRect().top + window.pageYOffset - covered - 24;
            window.scrollTo({ top: top < 0 ? 0 : top, behavior: behavior });
        }

        function showStep(index, scroll) {
            steps.forEach(function(step, i) {
                const isActive = i === index;
                step.classList.toggle('d-none', !isActive);
                step.style.display = isActive ? '' : 'none';
                step.setAttribute('aria-hidden', isActive ? 'false' : 'true');
            });

            // Button visibility
            setButtonVisibility(btnPrev, index !== 0);
            setButtonVisibility(btnNext, index !== steps.length - 1);
            setButtonVisibility(btnSubmit, index === steps.length - 1);

            currentStep = index;
            syncStepNav(index);
            // Not on the initial render: that would yank a restored step or an
            // in-page form the operator has already positioned.
            if (scroll) scrollWizardIntoView();
            container.dispatchEvent(new CustomEvent('dlux:wizard-step-change', {
                bubbles: true,
                detail: {
                    currentStep: index,
                    totalSteps: steps.length
                }
            }));
        }

        stepNavItems.forEach(function(item) {
            item.addEventListener('click', function() {
                const target = Number(item.dataset.dluxWizardStepTarget);
                if (Number.isInteger(target) && target >= 0 && target < steps.length) {
                    showStep(target, true);
                }
            });
        });

        btnNext.addEventListener('click', function() {
            // Validate visible required fields in the current step before proceeding
            var currentStepEl = steps[currentStep];
            var inputs = currentStepEl.querySelectorAll('input, select, textarea');
            var valid = true;

            inputs.forEach(function(input) {
                if (!input.checkValidity()) {
                    input.reportValidity();
                    valid = false;
                }
            });

            if (valid && currentStep < steps.length - 1) {
                showStep(currentStep + 1, true);
            }
        });

        btnPrev.addEventListener('click', function() {
            if (currentStep > 0) {
                showStep(currentStep - 1, true);
            }
        });

        showStep(currentStep);
    }

    // Auto-initialize for any wizard steps already in the DOM
    function scanAndInit() {
        // Look for forms or containers that have wizard steps
        var containers = document.querySelectorAll('form, .modal-body');
        containers.forEach(function(container) {
            if (container.querySelector('.wizard-step') && container.dataset.dluxWizardBound !== 'true') {
                initWizard(container);
            }
        });
    }

    // Run on DOMContentLoaded
    document.addEventListener('DOMContentLoaded', scanAndInit);

    // Use MutationObserver to detect AJAX-loaded content (dynamic modals)
    var observer = new MutationObserver(function(mutations) {
        for (var i = 0; i < mutations.length; i++) {
            var mutation = mutations[i];
            for (var j = 0; j < mutation.addedNodes.length; j++) {
                var node = mutation.addedNodes[j];
                if (node.nodeType === 1 && (node.querySelector('.wizard-step') || node.classList.contains('wizard-step'))) {
                    scanAndInit();
                    return;
                }
            }
        }
    });

    observer.observe(document.body, { childList: true, subtree: true });

})();
