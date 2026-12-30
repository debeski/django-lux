(function () {
    'use strict';

    const tooltipConfigs = [
        {
            name: 'dlux',
            selector: '[data-dlux-tooltip]',
            textAttribute: 'data-dlux-tooltip',
            placementAttribute: 'data-dlux-tooltip-placement',
            className: 'dlux-tooltip',
            defaultPlacement: 'top',
        },
        {
            name: 'sidebar',
            selector: '[data-dlux-sidebar-tooltip]',
            textAttribute: 'data-dlux-sidebar-tooltip',
            placementAttribute: 'data-dlux-sidebar-tooltip-placement',
            className: 'sidebar-tooltip',
            defaultPlacement: 'right',
        },
    ];

    const tooltipGap = 10;
    const viewportGap = 8;
    let tooltip = null;
    let tooltipTarget = null;
    let tooltipConfig = null;
    let tooltipFrame = 0;

    document.addEventListener('DOMContentLoaded', initTooltips);

    function initTooltips() {
        if (window.__dluxTooltipInitialized) {
            return;
        }
        window.__dluxTooltipInitialized = true;

        tooltip = document.createElement('div');
        tooltip.className = 'dlux-tooltip dlux-tooltip';
        tooltip.setAttribute('role', 'tooltip');
        document.body.appendChild(tooltip);

        document.addEventListener('pointerover', handlePointerOver);
        document.addEventListener('pointerout', handlePointerOut);
        document.addEventListener('focusin', handleFocusIn);
        document.addEventListener('focusout', handleFocusOut);
        document.addEventListener('click', handleClick, true);
        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                hideTooltip();
            }
        });
        window.addEventListener('scroll', handleScroll, true);
        window.addEventListener('resize', hideTooltip);
    }

    function matchTooltipTarget(source) {
        if (!(source instanceof Element)) {
            return null;
        }

        for (const config of tooltipConfigs) {
            const target = source.closest(config.selector);
            if (target && document.body.contains(target)) {
                return { target, config };
            }
        }
        return null;
    }

    function tooltipText(target, config) {
        return target && target.getAttribute(config.textAttribute);
    }

    function requestedPlacement(target, config) {
        const placement = target.getAttribute(config.placementAttribute);
        if (['top', 'right', 'bottom', 'left'].includes(placement)) {
            return placement;
        }
        return '';
    }

    function preferredPlacement(target, config) {
        // Honour an explicit placement, otherwise the configured default. Edge avoidance
        // is handled by the overflow-based candidate selection in positionTooltip(), so we
        // don't pre-flip to a side here based on coarse distance thresholds — that made
        // tooltips jump to the side even with plenty of room above the target.
        return requestedPlacement(target, config) || config.defaultPlacement || 'top';
    }

    function placementCandidates(preferred) {
        const fallback = {
            top: ['top', 'bottom', 'right', 'left'],
            bottom: ['bottom', 'top', 'right', 'left'],
            right: ['right', 'left', 'bottom', 'top'],
            left: ['left', 'right', 'bottom', 'top'],
        };
        return fallback[preferred] || fallback.top;
    }

    function coordinatesForPlacement(placement, targetRect, tooltipRect) {
        const centerX = targetRect.left + (targetRect.width / 2);
        const centerY = targetRect.top + (targetRect.height / 2);

        if (placement === 'bottom') {
            return {
                top: targetRect.bottom + tooltipGap,
                left: centerX - (tooltipRect.width / 2),
            };
        }
        if (placement === 'right') {
            return {
                top: centerY - (tooltipRect.height / 2),
                left: targetRect.right + tooltipGap,
            };
        }
        if (placement === 'left') {
            return {
                top: centerY - (tooltipRect.height / 2),
                left: targetRect.left - tooltipGap - tooltipRect.width,
            };
        }
        return {
            top: targetRect.top - tooltipGap - tooltipRect.height,
            left: centerX - (tooltipRect.width / 2),
        };
    }

    function overflowForPlacement(placement, coords, tooltipRect) {
        const viewportWidth = window.innerWidth || document.documentElement.clientWidth;
        const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
        const isVertical = placement === 'top' || placement === 'bottom';

        // Only the axis that anchors the tooltip to its target counts as real overflow —
        // overflow on the cross axis is fixed later by clamping (the tooltip slides to stay
        // on-screen while still pointing at the target). A placement is only disqualified on
        // the cross axis when the tooltip cannot fit within the viewport on that axis at all.
        if (isVertical) {
            const primary = Math.max(
                viewportGap - coords.top,
                (coords.top + tooltipRect.height + viewportGap) - viewportHeight,
                0
            );
            const crossFits = tooltipRect.width <= viewportWidth - (viewportGap * 2);
            return primary + (crossFits ? 0 : 1000);
        }

        const primary = Math.max(
            viewportGap - coords.left,
            (coords.left + tooltipRect.width + viewportGap) - viewportWidth,
            0
        );
        const crossFits = tooltipRect.height <= viewportHeight - (viewportGap * 2);
        return primary + (crossFits ? 0 : 1000);
    }

    function clamp(value, min, max) {
        if (max < min) {
            return min;
        }
        return Math.min(Math.max(value, min), max);
    }

    function positionTooltip() {
        if (!tooltipTarget || !tooltipConfig || !tooltipText(tooltipTarget, tooltipConfig)) {
            return;
        }

        const targetRect = tooltipTarget.getBoundingClientRect();
        // Measure the tooltip's own box, not the one the last placement left behind. It is
        // position:fixed with an auto width, so its shrink-to-fit width is bounded by the
        // space to the right of whatever `left` is still applied — a stale `left` (after a
        // resize, or from a target further right) collapses the measurement and walks the
        // tooltip a few pixels on every hover. Clearing the offsets here never paints: the
        // final coordinates are committed before this frame ends.
        tooltip.style.left = '0px';
        tooltip.style.top = '0px';
        const tooltipRect = tooltip.getBoundingClientRect();
        const viewportWidth = window.innerWidth || document.documentElement.clientWidth;
        const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
        const candidates = placementCandidates(preferredPlacement(tooltipTarget, tooltipConfig));
        let best = {
            placement: candidates[0],
            coords: coordinatesForPlacement(candidates[0], targetRect, tooltipRect),
            overflow: Infinity,
        };

        candidates.forEach((placement) => {
            const coords = coordinatesForPlacement(placement, targetRect, tooltipRect);
            const overflow = overflowForPlacement(placement, coords, tooltipRect);
            if (overflow < best.overflow) {
                best = { placement, coords, overflow };
            }
        });

        const top = clamp(best.coords.top, viewportGap, viewportHeight - tooltipRect.height - viewportGap);
        const left = clamp(best.coords.left, viewportGap, viewportWidth - tooltipRect.width - viewportGap);
        const targetCenterX = targetRect.left + (targetRect.width / 2);
        const targetCenterY = targetRect.top + (targetRect.height / 2);
        const arrowX = clamp(targetCenterX - left, 12, tooltipRect.width - 12);
        const arrowY = clamp(targetCenterY - top, 12, tooltipRect.height - 12);

        tooltip.dataset.placement = best.placement;
        tooltip.dataset.tooltipKind = tooltipConfig.name;
        const zoom = window.DluxDom?.zoom() || 1;
        const px = (value) => `${Math.round(value / zoom)}px`;
        tooltip.style.left = px(left);
        tooltip.style.top = px(top);
        tooltip.style.setProperty('--dlux-tooltip-arrow-x', px(arrowX));
        tooltip.style.setProperty('--dlux-tooltip-arrow-y', px(arrowY));
        tooltip.classList.add('show');
    }

    function showTooltip(target, config) {
        const text = tooltipText(target, config);
        if (!text) {
            return;
        }

        window.cancelAnimationFrame(tooltipFrame);
        tooltipTarget = target;
        tooltipConfig = config;
        tooltip.className = `dlux-tooltip ${config.className}`;
        tooltip.textContent = text;
        // Position before the tooltip is revealed and without moving it to (0, 0) first —
        // otherwise a fast hover from one target to the next briefly paints the still-
        // visible tooltip at the top-left corner before it snaps back into place.
        tooltipFrame = window.requestAnimationFrame(positionTooltip);
    }

    // The tooltip's target went with the page that was switched in place.
    document.addEventListener('dlux:page-content-loaded', () => {
        if (tooltipTarget && !tooltipTarget.isConnected) hideTooltip();
    });

    function hideTooltip() {
        window.cancelAnimationFrame(tooltipFrame);
        tooltipTarget = null;
        tooltipConfig = null;
        if (tooltip) {
            tooltip.classList.remove('show');
        }
    }

    // Tab scrolls its control into view, so the tooltip of a control the keyboard is on goes along.
    function handleScroll(event) {
        if (!tooltipTarget || !tooltipTarget.matches(':focus-visible')) {
            hideTooltip();
            return;
        }
        const scroller = event.target instanceof Element ? event.target : document.documentElement;
        window.cancelAnimationFrame(tooltipFrame);
        tooltipFrame = window.requestAnimationFrame(() => {
            if (inView(tooltipTarget, scroller)) {
                positionTooltip();
            } else {
                tooltip.classList.remove('show');
            }
        });
    }

    function inView(target, scroller) {
        const box = target.getBoundingClientRect();
        const clip = scroller !== document.documentElement && scroller.contains(target)
            ? scroller.getBoundingClientRect() : { top: 0, left: 0, bottom: Infinity, right: Infinity };
        return box.bottom > Math.max(0, clip.top) && box.top < Math.min(window.innerHeight, clip.bottom)
            && box.right > Math.max(0, clip.left) && box.left < Math.min(window.innerWidth, clip.right);
    }

    function handlePointerOver(event) {
        const match = matchTooltipTarget(event.target);
        if (match) {
            showTooltip(match.target, match.config);
        }
    }

    function handlePointerOut(event) {
        if (!tooltipTarget) {
            return;
        }
        const nextTarget = event.relatedTarget;
        if (nextTarget instanceof Node && tooltipTarget.contains(nextTarget)) {
            return;
        }
        hideTooltip();
    }

    function handleFocusIn(event) {
        const match = matchTooltipTarget(event.target);
        if (match && event.target.matches(':focus-visible')) {
            showTooltip(match.target, match.config);
        }
    }

    // A press on what is switched off does nothing else, and a finger has no other way to its reason.
    function handleClick(event) {
        const match = matchTooltipTarget(event.target);
        if (match && match.target.matches('[aria-disabled="true"]:not(:disabled)')) {
            showTooltip(match.target, match.config);
        } else {
            hideTooltip();
        }
    }

    function handleFocusOut(event) {
        if (tooltipTarget && event.target === tooltipTarget) {
            hideTooltip();
        }
    }
}());
