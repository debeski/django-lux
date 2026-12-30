/**
 * Dlux Context Menu
 * A generic, data-driven context menu for the DjangoLux ecosystem.
 */

(function() {
    'use strict';

    // Namespace
    window.DluxContextMenu = window.DluxContextMenu || {};

    // Internal State
    const LONG_PRESS_DURATION = 400; // ms
    // A finger never rests on one point: only a move past this many pixels is a scroll.
    const PRESS_SLACK = 12;
    let pressAt = null;
    let openedByPress = false;
    let pressTimer = null;
    let currentTarget = null;
    let menuElement = null;
    let activeActions = [];

    // Initialize
    if (window.DluxDom) window.DluxDom.ready(init);
    else document.addEventListener('DOMContentLoaded', init);

    function init() {
        if (window.__dluxContextMenuInitialized) return;
        window.__dluxContextMenuInitialized = true;

        // Create Menu DOM if not exists
        if (!document.getElementById('dluxContextMenu')) {
            createMenuDOM();
        }
        menuElement = document.getElementById('dluxContextMenu');

        // Global Event Delegation for Context Menu
        document.addEventListener('contextmenu', handleGlobalContextMenu);
        
        // Mobile Long Press Delegation
        document.addEventListener('touchstart', handleGlobalTouchStart, { passive: false });
        document.addEventListener('touchend', handleGlobalTouchEnd, { passive: false });
        document.addEventListener('touchcancel', handleGlobalTouchEnd);
        document.addEventListener('touchmove', handleGlobalTouchMove, { passive: true });

        // Close menu on interaction
        document.addEventListener('click', hideMenu);
        document.addEventListener('scroll', hideMenu, { passive: true });

        // Dedicated actions-column three-dot trigger (row_actions_style column/both).
        // Registered after hideMenu so, on the opening click, hideMenu runs first
        // and bails (see its guard), then this opens the menu.
        document.addEventListener('click', handleGlobalActionsTrigger);
        
        // Handle Menu Action Clicks
        menuElement.addEventListener('click', handleActionClick);

        // Global Double Click for "Quick Actions" (View)
        document.addEventListener('dblclick', handleGlobalDoubleClick);

        // Initialize Subsection Logic (Legacy/Specific Support)
        initSubsectionLogic();
    }

    function createMenuDOM() {
        const div = document.createElement('div');
        div.id = 'dluxContextMenu';
        div.className = 'context-menu'; // Uses existing CSS class
        div.style.display = 'none';
        document.body.appendChild(div);
    }

    // ============================================================
    // Event Handlers
    // ============================================================

    function handleGlobalContextMenu(e) {
        const target = e.target.closest('[data-dlux-context]');
        if (!target) return;

        e.preventDefault();
        e.stopPropagation();
        
        currentTarget = target;
        openMenu(target, e.clientX, e.clientY);
    }

    function handleGlobalDoubleClick(e) {
        const target = e.target.closest('[data-dlux-context]');
        if (!target) return;

        const actions = getActionsForTarget(target);
        // Constraint: Only execute if action explicitly has dblclick: true
        const quickAction = actions.find(a => a.dblclick === true);

        if (quickAction) {
            e.preventDefault();
            executeAction(quickAction, target);
        }
    }

    function handleGlobalActionsTrigger(e) {
        const btn = e.target.closest('.dlux-row-actions-trigger');
        if (!btn) return;
        e.preventDefault();
        const target = btn.closest('[data-dlux-actions]');
        if (!target) return;
        // Toggle closed when the same row's menu is already open.
        if (menuElement && menuElement.classList.contains('show') && currentTarget === target) {
            menuElement.classList.remove('show');
            menuElement.style.display = 'none';
            return;
        }
        currentTarget = target;
        const rect = btn.getBoundingClientRect();
        openMenu(target, rect.left, rect.bottom + 4);
    }

    function handleGlobalTouchStart(e) {
        const target = e.target.closest('[data-dlux-context]');
        if (!target) return;

        handleGlobalTouchEnd();
        openedByPress = false;
        if (e.touches.length > 1) return;
        currentTarget = target;
        pressAt = { x: e.touches[0].clientX, y: e.touches[0].clientY };
        // Visual feedback
        target.classList.add('context-pressing');

        pressTimer = setTimeout(() => {
            if (navigator.vibrate) navigator.vibrate(50);
            pressTimer = null;
            openedByPress = true;
            openMenu(target, pressAt.x, pressAt.y);
        }, LONG_PRESS_DURATION);
    }

    function handleGlobalTouchMove(e) {
        const touch = e.touches[0];
        if (pressTimer && Math.hypot(touch.clientX - pressAt.x, touch.clientY - pressAt.y) > PRESS_SLACK) handleGlobalTouchEnd();
    }

    function handleGlobalTouchEnd(e) {
        // The click that may follow would close the menu again.
        if (e && e.type === 'touchend' && openedByPress && e.cancelable) e.preventDefault();
        if (e) openedByPress = false;
        if (pressTimer) {
            clearTimeout(pressTimer);
            pressTimer = null;
        }
        if (currentTarget) {
            currentTarget.classList.remove('context-pressing');
        }
    }

    // ============================================================
    // Menu Logic
    // ============================================================

    function openMenu(target, x, y) {
        // 1. Get Actions
        activeActions = getActionsForTarget(target);
        if (!activeActions || activeActions.length === 0) return;

        // 2. Render Actions
        renderMenu(activeActions);

        // 3. Position and Show
        menuElement.style.display = 'block';
        menuElement.classList.add('show');
        
        // Position logic
        // Not its box: the menu is still growing.
        const zoom = window.DluxDom?.zoom() || 1;
        const width = menuElement.offsetWidth * zoom;
        const height = menuElement.offsetHeight * zoom;
        const left = x + width > window.innerWidth ? window.innerWidth - width - 10 : x;
        const top = y + height > window.innerHeight ? window.innerHeight - height - 10 : y;
        menuElement.style.left = `${Math.max(0, left) / zoom}px`;
        menuElement.style.top = `${Math.max(0, top) / zoom}px`;
    }

    function hideMenu(e) {
        // Don't let the click that OPENS the actions dropdown immediately close it;
        // handleGlobalActionsTrigger (registered later) handles opening/toggling.
        if (e && e.type === 'click' && e.target && e.target.closest &&
            e.target.closest('.dlux-row-actions-trigger')) {
            return;
        }
        if (menuElement) {
            menuElement.classList.remove('show');
            menuElement.style.display = 'none';
        }
    }

    function getActionsForTarget(target) {
        // Option 1: Inline JSON
        if (target.dataset.dluxActions) {
            try {
                return JSON.parse(target.dataset.dluxActions);
            } catch (e) {
                console.warn('DluxContextMenu: Invalid JSON in data-dlux-actions', e);
                return [];
            }
        }
        // Option 2: ID Reference to Script Tag (for large menus)
        if (target.dataset.dluxActionsId) {
            const el = document.getElementById(target.dataset.dluxActionsId);
            if (el) {
                try {
                    return JSON.parse(el.textContent);
                } catch (e) {
                    console.warn('DluxContextMenu: Invalid JSON in script block', e);
                }
            }
        }
        // Option 3: Legacy/Fallback (Subsections)
        if (target.classList.contains('subsection-checkbox-label')) {
            return getSubsectionActions(target);
        }
        
        return [];
    }

    function renderMenu(actions) {
        menuElement.innerHTML = '';

        actions.forEach(action => {
            if (action.type === 'divider') {
                const div = document.createElement('div');
                div.className = 'context-menu-divider';
                menuElement.appendChild(div);
                return;
            }

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `context-menu-item ${action.cls || ''}`;
            if (action.textClass) btn.classList.add(action.textClass);
            
            // A project's row actions may label themselves with record data, so
            // the label is text and the icon only ever a class list.
            if (action.icon) {
                const icon = document.createElement('i');
                icon.className = action.icon;
                btn.append(icon, ' ');
            }
            btn.append(String(action.label ?? ''));
            
            // Store action data on button for click handler
            btn.dataset.actionIndex = actions.indexOf(action);
            
            menuElement.appendChild(btn);
        });
    }

    function handleActionClick(e) {
        const btn = e.target.closest('.context-menu-item');
        if (!btn) return;

        const index = btn.dataset.actionIndex;
        const action = activeActions[index];
        
        if (!action) return;

        executeAction(action, currentTarget);
        hideMenu();
    }

    // A known type wins: a form action carries its POST target in `url`, so reading
    // `url` first would open it as a GET link. Any other type, or none, falls back
    // to what the action carries.
    function actionType(action) {
        if (action.type === 'link') return 'url';
        if (['form', 'url', 'event'].includes(action.type)) return action.type;
        const fallback = action.url ? 'url' : (eventName(action) ? 'event' : '');
        if (action.type && fallback) {
            console.warn(`DluxContextMenu: unknown type "${action.type}" of action "${action.label}", used as "${fallback}"`);
        }
        return fallback;
    }

    function eventName(action) {
        return action.event || action.action || '';
    }

    function executeAction(action, target) {
        const type = actionType(action);
        const runnable = type === 'event' ? eventName(action) : (type && action.url);
        if (!runnable) {
            console.warn(`DluxContextMenu: action "${action.label}" (type "${action.type || ''}") has nothing to run`);
            return;
        }

        if (type === 'event') {
            target.dispatchEvent(new CustomEvent(eventName(action), {
                bubbles: true,
                cancelable: true,
                detail: {
                    originalTarget: target,
                    action: action,
                    data: action.data
                }
            }));
            return;
        }

        if (action.confirm && !confirm(action.confirm)) return;
        if (type === 'form') submitForm(action.url, action.data);
        else openActionUrl(action);
    }

    function shouldOpenInNewTab(action) {
        return action && (
            action.target === '_blank' ||
            action.newTab === true ||
            action.openInNewTab === true
        );
    }

    function openActionUrl(action) {
        if (!action || !action.url) return;

        if (shouldOpenInNewTab(action)) {
            const opened = window.open(action.url, '_blank', 'noopener,noreferrer');
            if (opened) opened.opener = null;
            return;
        }

        window.location.href = action.url;
    }

    function submitForm(url, data) {
        const form = document.createElement('form');
        form.method = 'POST';
        form.action = url;
        
        // Add CSRF
        const csrf = csrfToken();
        if (csrf) {
            const inp = document.createElement('input');
            inp.type = 'hidden';
            inp.name = 'csrfmiddlewaretoken';
            inp.value = csrf;
            form.appendChild(inp);
        }

        if (data) {
            for (const [key, value] of Object.entries(data)) {
                const inp = document.createElement('input');
                inp.type = 'hidden';
                inp.name = key;
                inp.value = value;
                form.appendChild(inp);
            }
        }
        
        document.body.appendChild(form);
        form.submit();
        document.body.removeChild(form);
    }
    
    // The page's token first: a project names its CSRF cookie itself
    // (CSRF_COOKIE_NAME = '<project>_csrftoken'), so `csrftoken` is only a fallback.
    function csrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content) return meta.content;
        const input = document.querySelector('[name=csrfmiddlewaretoken]');
        if (input && input.value) return input.value;
        return getCookie('csrftoken') || '';
    }

    function getCookie(name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            const cookies = document.cookie.split(';');
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                // Does this cookie string begin with the name we want?
                if (cookie.substring(0, name.length + 1) === (name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }

    // ============================================================
    // Legacy / Specific Logic (Subsections)
    // ============================================================
    
    // Helper to generate actions for the old subsection system
    function getSubsectionActions(target) {
        const isLocked = target.dataset.locked === 'true';
        // Check if there is specific logic in translations for "Edit" etc
        // For now hardcoding or using what was there.
        // We can check if a translation object exists globally.
        const dluxStrings = window.DLUX_STRINGS || {};

        const actions = [
            {
                label: dluxStrings.edit_label || 'Edit',
                icon: 'bi bi-pencil',
                type: 'event',
                event: 'dlux:subsection:edit'
            },
            { type: 'divider' },
            {
                label: dluxStrings.delete_label || 'Delete',
                icon: 'bi bi-trash',
                textClass: 'text-danger',
                type: 'event',
                event: 'dlux:subsection:delete',
                disabled: isLocked
            }
        ];
        return actions;
    }

    // Initialize the specific logic for Subsections (Inline Editing)
    function initSubsectionLogic() {
        // Listen for the events we dispatch
        document.body.addEventListener('dlux:subsection:edit', function(e) {
            const target = e.detail.originalTarget;
            handleSubsectionEdit(target);
        });

        document.body.addEventListener('dlux:subsection:delete', function(e) {
            const target = e.detail.originalTarget;
            handleSubsectionDelete(target);
        });

        // Inline Add Button Helper (Keep existing logic)
        document.body.addEventListener('click', function(e) {
            const btn = e.target.closest('.add-subsection-btn');
            if (btn) {
                handleInlineAdd(e, btn);
            }
        });
    }

    // Ported Logic for Subsection Inline Edit
    function handleSubsectionEdit(currentTarget) {
        const subId = currentTarget.dataset.subId;
        const subName = currentTarget.dataset.subName;
        
        // Find CSRF from add button
        const container = currentTarget.closest('.d-flex');
        const addBtn = container ? container.querySelector('.add-subsection-btn') : document.querySelector('.add-subsection-btn');
        const csrfToken = addBtn ? addBtn.dataset.csrf : '';

        // UI Transformation
        const label = currentTarget;
        const checkboxId = label.getAttribute('for');
        const checkbox = document.getElementById(checkboxId);
        
        label.style.display = 'none';
        checkbox.style.display = 'none';

        const input = document.createElement('input');
        input.type = 'text';
        input.value = subName;
        input.className = 'form-control textinput pt-1 d-inline-block';
        input.style.width = Math.max(subName.length * 10 + 50, 150) + 'px';
        input.dir = 'rtl';
        input.dataset.originalName = subName;

        label.parentNode.insertBefore(input, label.nextSibling);
        input.focus();

        const finishEdit = (save) => {
            if (input.parentNode) {
                if (save) {
                    saveEditSubsection(input, subId, csrfToken, label, checkbox, addBtn);
                } else {
                    input.remove();
                    label.style.display = '';
                    checkbox.style.display = '';
                }
            }
        };

        input.addEventListener('keydown', function(ev) {
            if (ev.key === 'Enter') {
                ev.preventDefault();
                finishEdit(true);
            } else if (ev.key === 'Escape') {
                finishEdit(false);
            }
        });

         input.addEventListener('blur', function() {
            if (input.value.trim() && input.value.trim() !== subName) {
                finishEdit(true);
            } else {
                finishEdit(false);
            }
        });
    }

    function saveEditSubsection(input, subId, csrfToken, label, checkbox, addBtn) {
       if (input.dataset.saving) return;
       const newName = input.value.trim();
       if (!newName || newName === input.dataset.originalName) {
           input.remove();
           label.style.display = '';
           checkbox.style.display = '';
           return;
       }

       input.dataset.saving = 'true';
       input.disabled = true;

       const formData = new FormData();
       formData.append('name', newName);
       formData.append('csrfmiddlewaretoken', csrfToken);

       // Build Query
       let queryParams = '';
       if (addBtn) {
           const queryParts = [
               `model=${addBtn.dataset.childModel}`,
               `parent=${addBtn.dataset.parentModel}`,
           ];
           if (addBtn.dataset.parentId) queryParts.push(`parent_id=${addBtn.dataset.parentId}`);
           if (addBtn.dataset.parentField) queryParts.push(`parent_field=${addBtn.dataset.parentField}`);
           queryParams = `?${queryParts.join('&')}`;
       }
       
       const editUrlTemplate = addBtn ? addBtn.dataset.editUrlTemplate : '';
       const editUrl = editUrlTemplate ? editUrlTemplate.replace('{id}', subId) : '';

       if (!editUrl) {
           alert('Error: Edit URL not found');
           input.remove();
           label.style.display = '';
           checkbox.style.display = '';
           return;
       }

       fetch(`${editUrl}${queryParams}`, {
           method: 'POST',
           body: formData,
           headers: {'X-Requested-With': 'XMLHttpRequest'}
       })
       .then(r => r.json())
       .then(data => {
           if (data.success) {
               input.remove();
               label.style.display = '';
               checkbox.style.display = '';
               
               const lockIcon = label.querySelector('i.bi-lock-fill');
               label.textContent = data.name + ' ';
               if (lockIcon) label.appendChild(lockIcon);
               label.dataset.subName = data.name;
           } else {
               alert(data.error || 'Error saving');
               input.disabled = false;
               delete input.dataset.saving;
               input.focus();
           }
       })
       .catch(e => {
           console.error(e);
           alert(window.dluxString('request_failed', 'The server could not be reached. Try again.'));
           input.disabled = false;
           delete input.dataset.saving;
       });
    }

    function handleSubsectionDelete(currentTarget) {
         const subId = currentTarget.dataset.subId;
         const subName = currentTarget.dataset.subName;
         const isLocked = currentTarget.dataset.locked === 'true';

         if (isLocked) {
             alert(window.dluxString('delete_error_related', 'Cannot delete record because it is linked to other items.'));
             return;
         }

         if (!confirm(window.dluxDeleteQuestion(subName))) return;

         // Find delete form or create one
         const container = currentTarget.closest('.d-flex');
         const addBtn = container ? container.querySelector('.add-subsection-btn') : document.querySelector('.add-subsection-btn');
         
         const deleteUrlTemplate = addBtn ? addBtn.dataset.deleteUrlTemplate : '';
         const deleteUrl = deleteUrlTemplate ? deleteUrlTemplate.replace('{id}', subId) : '';
         
         if (!deleteUrl) {
             alert('Delete URL not found');
             return;
         }

         let queryParams = '';
         if (addBtn) {
             const queryParts = [
                `model=${addBtn.dataset.childModel}`,
                `parent=${addBtn.dataset.parentModel}`,
             ];
             if (addBtn.dataset.parentId) queryParts.push(`parent_id=${addBtn.dataset.parentId}`);
             if (addBtn.dataset.parentField) queryParts.push(`parent_field=${addBtn.dataset.parentField}`);
             queryParams = `?${queryParts.join('&')}`;
         }

         fetch(`${deleteUrl}${queryParams}`, {
             method: 'POST',
             headers: {
                 'X-CSRFToken': csrfToken(),
                 'X-Requested-With': 'XMLHttpRequest'
             }
         })
         .then(r => r.json())
         .then(data => {
             if (data.success) {
                 window.location.reload();
                 return;
             }
             if (data.related) {
                 alert((data.error || window.dluxString('delete_blocked_title', 'This cannot be deleted.')) + '\n\n' + buildRelatedText(data.related));
             } else {
                 alert(data.error || window.dluxString('delete_blocked_title', 'This cannot be deleted.'));
             }
         })
         .catch(e => {
             console.error(e);
             alert(window.dluxString('request_failed', 'The server could not be reached. Try again.'));
         });
    }

    function buildRelatedText(relatedData) {
        const lines = [];
        Object.keys(relatedData || {}).forEach(function (label) {
            const items = relatedData[label] || [];
            if (items.length) lines.push(`${label}: ${items.join(', ')}`);
        });
        return lines.join('\n');
    }

    function handleInlineAdd(e, btn) {
        // ... (Keep existing inline add logic mostly as is for simplicity, or refactor later)
        // For brevity, assuming the existing logic is copied here.
        // It's quite long, so I will paste the previous implementation but wrapped.
        
        const container = btn.closest('.d-flex');
        const csrfToken = btn.dataset.csrf; 
        const fieldName = btn.dataset.fieldName || 'sub_affiliates';
        const addUrl = btn.dataset.addUrl;
        const parentModel = btn.dataset.parentModel;
        const parentId = btn.dataset.parentId;
        const parentField = btn.dataset.parentField;
        const childModel = btn.dataset.childModel;
        
        const inputWrapper = document.createElement('div');
        inputWrapper.className = 'position-relative d-inline-block';
        
        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'form-control textinput h-100';
        input.placeholder = '...';
        input.style.width = '150px';
        input.dir = 'rtl';
        
        inputWrapper.appendChild(input);
        container.insertBefore(inputWrapper, btn);
        input.focus();
        
        const save = () => {
             saveNewSubsection(input, parentModel, childModel, csrfToken, fieldName, addUrl, parentId, parentField);
        };

        input.addEventListener('keydown', function(ev) {
            if (ev.key === 'Enter') { ev.preventDefault(); save(); }
            else if (ev.key === 'Escape') inputWrapper.remove();
        });
        
        input.addEventListener('blur', function() {
            if (input.value.trim()) save();
            else inputWrapper.remove();
        });
    }

    function saveNewSubsection(input, parentModel, childModel, csrfToken, fieldName, addUrl, parentId, parentField) {
        if (input.dataset.saving) return; 
        const name = input.value.trim();
        if (!name) return;
        
        input.dataset.saving = 'true';
        input.disabled = true;
        
        const formData = new FormData();
        formData.append('name', name);
        formData.append('csrfmiddlewaretoken', csrfToken);
        
        const queryParts = [`model=${childModel}`, `parent=${parentModel}`];
        if (parentId) queryParts.push(`parent_id=${parentId}`);
        if (parentField) queryParts.push(`parent_field=${parentField}`);
        const query = `?${queryParts.join('&')}`;
        
        fetch(`${addUrl}${query}`, {
            method: 'POST', body: formData, headers: {'X-Requested-With': 'XMLHttpRequest'}
        })
        .then(r => r.json())
        .then(data => {
            if (data.success) {
                const wrapper = input.parentElement;
                const container = wrapper.parentElement;
                const emptyMsg = container.querySelector('.subsection-empty');
                if (emptyMsg) emptyMsg.remove();

                const checkboxId = `id_${fieldName}_new_${data.id}`;
                const checkboxHTML = `
                    <input type="checkbox" name="${fieldName}" value="${data.id}" class="btn-check" id="${checkboxId}" checked>
                    <label class="btn btn-outline-secondary subsection-checkbox-label dlux-subsection-checkbox-label"
                           for="${checkboxId}"
                           data-sub-id="${data.id}" data-sub-name="${name}"
                           data-dlux-context="true"
                           data-locked="false">
                      ${name}
                    </label>
                `;
                wrapper.outerHTML = checkboxHTML;
            } else {
                alert(data.error || 'Error');
                input.disabled = false;
                delete input.dataset.saving;
                input.focus();
            }
        })
        .catch(err => {
            console.error(err);
            alert(window.dluxString('request_failed', 'The server could not be reached. Try again.'));
            input.disabled = false;
             delete input.dataset.saving;
        });
    }

    // ============================================================
    // Generic Handlers for Scaffolded App Tables
    // These provide fallback handling when section_manager.js isn't loaded
    // ============================================================

    // Helper to build URL for scaffolded apps (assumes standard URL patterns)
    function buildAppUrl(app, model, action, id) {
        // Scaffolded apps use URL patterns like:
        // - List: /{app}/
        // - Add: /{app}/add/
        // - Edit: /{app}/{pk}/edit/
        // - View: /{app}/{pk}/ (needs to be added to scaffold)
        // - Delete: /{app}/{pk}/delete/ (needs to be added to scaffold)
        if (action === 'view') {
            return `/${app}/${id}/`;
        } else if (action === 'edit') {
            return `/${app}/${id}/edit/`;
        } else if (action === 'delete') {
            return `/${app}/${id}/delete/`;
        }
        return null;
    }

    // Generic Handlers for Scaffolded App Tables
    // These only run when section_manager.js is NOT active on the page.
    // Detection: #sectionData element is present only on section manager pages.
    function isSectionManagerActive() {
        return !!document.getElementById('sectionData');
    }

    // These are attached on `window` so they run LAST in the bubble chain, after
    // any host listener. A host that handles the record itself (e.g. opens a modal)
    // should call `event.preventDefault()` on a normal listener to opt out of the
    // scaffold navigation — no capture phase or stopImmediatePropagation required.
    window.addEventListener('dlux:record:view', function(e) {
        if (e.defaultPrevented || isSectionManagerActive()) return;

        const data = e.detail.data;
        if (!data || !data.app || !data.model) return;

        const url = buildAppUrl(data.app, data.model, 'view', data.id);
        if (url) {
            window.location.href = url;
        }
    });

    window.addEventListener('dlux:record:edit', function(e) {
        if (e.defaultPrevented || isSectionManagerActive()) return;

        const data = e.detail.data;
        if (!data || !data.app || !data.model) return;

        const url = buildAppUrl(data.app, data.model, 'edit', data.id);
        if (url) {
            window.location.href = url;
        }
    });

    /** Posts to the row's own delete address. It answers with JSON (`success`, or `error` and
     *  `related`), or with a redirect as any form view does. */
    async function deleteAt(data) {
        const url = new URL(data.delete_url, window.location.href);
        if (url.origin !== window.location.origin) return;
        let error = window.dluxString('request_failed', 'The server could not be reached. Try again.');
        try {
            const response = await fetch(url, {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() || '', Accept: 'application/json' },
                credentials: 'same-origin',
                redirect: 'manual', // The page that follows shows the notice of the delete.
            });
            const answer = await response.json().catch(() => null);
            if (response.type === 'opaqueredirect' || (response.ok && (!answer || answer.success !== false) && !answer?.error)) {
                const model = data.app && data.model ? `${data.app}.${data.model}`.toLowerCase() : '';
                const redrawn = model && window.DluxTables ? await window.DluxTables.refresh(model) : false;
                if (redrawn) return;
                if (window.DluxInplace) window.DluxInplace.refresh();
                else window.location.reload();
                return;
            }
            error = (answer?.error || window.dluxString('delete_blocked_title', 'This cannot be deleted.'))
                + (window.dluxRelatedText ? window.dluxRelatedText(answer?.related) : '');
        } catch (_error) {
            // The message above says it.
        }
        alert(error);
    }

    window.addEventListener('dlux:record:delete', function(e) {
        if (e.defaultPrevented || isSectionManagerActive()) return;

        const data = e.detail.data;
        if (data && data.delete_url) {
            if (confirm(window.dluxDeleteQuestion(data.name))) deleteAt(data);
            return;
        }
        if (!data || !data.app || !data.model) return;
        if (!confirm(window.dluxDeleteQuestion(data.name))) return;

        const url = buildAppUrl(data.app, data.model, 'delete', data.id);
        if (url) {
            submitForm(url, { pk: data.id });
        }
    });

})();
