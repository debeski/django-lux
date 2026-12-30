(function () {
    'use strict';

    const PROGRESS_REFRESH_MS = 3000;

    function csrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute('content') : '';
    }

    function postJSON(url) {
        return fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'X-CSRFToken': csrfToken(),
                'X-Requested-With': 'XMLHttpRequest',
            },
        }).then(function (response) {
            if (!response.ok) {
                throw new Error('Request failed');
            }
            return response.json();
        });
    }

    function endpoint(root, id, action) {
        const fallback = window.dluxEndpoint
            ? window.dluxEndpoint('notificationsList', null, '/sys/api/notifications/')
            : (window.dluxUrl ? window.dluxUrl('/sys/api/notifications/') : '/sys/api/notifications/');
        const base = (root.dataset.listUrl || fallback).replace(/\/$/, '');
        return base + '/' + encodeURIComponent(id) + '/' + action + '/';
    }

    function updateBadge(root, count, level) {
        const badge = root.querySelector('[data-dlux-notifications-badge]');
        if (!badge) {
            return;
        }
        if (root.dataset.badgeEnabled !== 'true' || !count) {
            badge.classList.add('d-none');
            badge.textContent = '';
            return;
        }
        badge.className = 'dlux-notifications__badge dlux-notifications__badge--' + (level || 'info');
        badge.textContent = count > 99 ? '99+' : String(count);
    }

    function unreadBadge(entry) {
        return entry.querySelector(':scope > [data-dlux-sidebar-notification-badge], :scope > h2 button [data-dlux-sidebar-notification-badge]');
    }

    function unreadKeys(entry) {
        return Array.from(new Set((entry.dataset.dluxSidebarNotificationKeys || '').split(/\s+/).filter(Boolean)));
    }

    function showUnread(badge, count) {
        const root = badge.closest('[data-dlux-sidebar-unread-label]');
        const enabled = !root || root.dataset.dluxSidebarNotificationBadgesEnabled === 'true';
        badge.dataset.dluxCount = count;
        badge.classList.toggle('d-none', !enabled || !count);
        badge.textContent = count > 99 ? '99+' : (count ? String(count) : '');
        const label = root ? root.dataset.dluxSidebarUnreadLabel : 'unread notifications';
        const accessibleLabel = count + ' ' + (label || 'unread notifications');
        badge.setAttribute('aria-label', accessibleLabel);
        badge.title = accessibleLabel;
    }

    function updateSidebarSectionBadges(sectionCounts) {
        const counts = sectionCounts && typeof sectionCounts === 'object' ? sectionCounts : {};
        document.querySelectorAll('[data-dlux-sidebar-notification-keys]').forEach(function (entry) {
            const badge = unreadBadge(entry);
            if (!badge) {
                return;
            }
            showUnread(badge, unreadKeys(entry).reduce(function (total, key) {
                return total + Math.max(0, Number(counts[key]) || 0);
            }, 0));
            if (entry.matches('.sidebar-group-node')) {
                drawFolderBadge(entry);
            }
        });
    }

    // The number or dot of a project's own on a menu entry (dlux/menu_badges.py), drawn as the server does.
    function drawMenuBadge(slot, value, text) {
        slot.textContent = '';
        if (!value) {
            return;
        }
        const strings = window.DLUX_STRINGS || {};
        const dot = value === true;
        const mark = document.createElement('span');
        mark.className = 'dlux-sidebar-notification-badge' + (dot ? ' dlux-sidebar-notification-badge--dot' : '');
        mark.dataset.dluxMenuBadgeValue = dot ? '' : String(value);
        mark.setAttribute('aria-hidden', 'true');
        mark.textContent = dot ? '' : (value > 99 ? '99+' : String(value));
        const spoken = document.createElement('span');
        spoken.className = 'visually-hidden';
        spoken.textContent = (text || (dot ? strings.menu_badge_dot : strings.menu_badge_count) || '{count}')
            .replaceAll('{count}', dot ? '' : String(value)).trim();
        slot.append(mark, ' ', spoken);
    }

    function menuBadgeSlot(host, name) {
        let slot = Array.from(host.children).find(function (child) { return child.matches('.dlux-menu-badge'); });
        if (!slot) {
            slot = document.createElement('span');
            slot.className = 'dlux-menu-badge';
            slot.dataset.dluxMenuBadge = name;
            host.append(slot);
        }
        return slot;
    }

    function valueInSlot(slot) {
        const mark = slot.querySelector('[data-dlux-menu-badge-value]');
        return mark ? (Number(mark.dataset.dluxMenuBadgeValue) || true) : 0;
    }

    // One badge for a folder: its own page and the pages in it, each counted once, and what is unread.
    function drawFolderBadge(folder) {
        const button = folder.querySelector('.sidebar-folder-button');
        const values = Array.from(new Map(Array.from(folder.querySelectorAll('a[data-url-name]'), function (link) {
            const slot = link.querySelector(':scope > .dlux-menu-badge');
            return [link.dataset.urlName, slot ? valueInSlot(slot) : 0];
        })).values()).filter(Boolean);
        if (!values.length && !button.querySelector(':scope > .dlux-menu-badge')) {
            return;
        }
        const unread = button.querySelector(':scope > [data-dlux-sidebar-notification-badge]:not(.d-none)');
        const sum = values.reduce(function (total, one) { return total + (one === true ? 0 : one); }, 0);
        drawMenuBadge(menuBadgeSlot(button, 'folder:' + folder.dataset.entryId),
            values.length > 0 && ((sum + (unread ? Number(unread.dataset.dluxCount) || 0 : 0)) || true));
    }

    function setMenuBadge(urlName, value, text) {
        const shown = value === true || Math.max(0, Math.floor(Number(value)) || 0);
        document.querySelectorAll('#sidebar a[data-url-name], .dlux-bottom-bar a[data-url-name]').forEach(function (link) {
            if (link.dataset.urlName !== urlName) {
                return;
            }
            const slot = menuBadgeSlot(link, urlName);
            drawMenuBadge(slot, shown, text || slot.dataset.dluxMenuBadgeText);
            const folder = link.closest('.sidebar-group-node');
            const own = unreadBadge(link);
            if (own) {
                takeUnreadOut(own, link, folder);
            }
            if (folder) {
                drawFolderBadge(folder);
            }
        });
    }

    // The badge takes the place of the unread count, so the folder no longer counts that either.
    function takeUnreadOut(badge, link, folder) {
        const keys = unreadKeys(link);
        const count = Number(badge.dataset.dluxCount) || 0;
        badge.remove();
        link.removeAttribute('data-dlux-sidebar-notification-keys');
        const folderBadge = folder && unreadBadge(folder);
        const stillThere = folder && Array.from(folder.querySelectorAll('a[data-dlux-sidebar-notification-keys]'), unreadKeys).flat();
        if (folderBadge && !keys.some(function (key) { return stillThere.includes(key); })) {
            folder.dataset.dluxSidebarNotificationKeys = unreadKeys(folder).filter(function (key) { return !keys.includes(key); }).join(' ');
            showUnread(folderBadge, Math.max(0, (Number(folderBadge.dataset.dluxCount) || 0) - count));
        }
    }

    window.DluxMenu = { setBadge: setMenuBadge };

    function createItem(root, item) {
        const metadata = item.metadata || {};
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'dlux-notifications__item' + (item.read ? '' : ' dlux-notifications__item--unread');
        button.dataset.dluxNotificationItem = 'true';
        button.dataset.id = item.id;
        button.dataset.readUrl = endpoint(root, item.id, 'read');
        button.dataset.dismissUrl = endpoint(root, item.id, 'dismiss');
        button.dataset.title = item.title || '';
        button.dataset.message = item.message || '';
        button.dataset.level = item.level || 'info';
        button.dataset.source = item.source || '';
        button.dataset.action = item.action || '';
        button.dataset.origin = item.origin || '';
        button.dataset.targetUrl = item.target_url || '';
        button.dataset.locked = metadata.locked ? 'true' : 'false';
        button.dataset.progress = String(metadata.progress || 0);
        button.dataset.progressMessage = metadata.progress_message || '';
        button.dataset.backupProgress = metadata.backup_progress ? 'true' : 'false';
        button.dataset.changes = JSON.stringify(item.changes || []);

        const dot = document.createElement('span');
        dot.className = 'dlux-notifications__dot dlux-notifications__dot--' + (item.level || 'info');
        button.appendChild(dot);

        const body = document.createElement('span');
        body.className = 'dlux-notifications__item-body';
        const title = document.createElement('span');
        title.className = 'dlux-notifications__item-title';
        title.textContent = item.title || item.message || '';
        body.appendChild(title);
        if (item.origin) {
            const meta = document.createElement('span');
            meta.className = 'dlux-notifications__item-meta';
            meta.textContent = item.origin;
            body.appendChild(meta);
        }
        if (metadata.backup_progress) {
            const progress = document.createElement('progress');
            progress.className = 'dlux-notifications__progress';
            progress.max = 100;
            progress.value = Math.max(0, Math.min(Number(metadata.progress) || 0, 100));
            const label = document.createElement('small');
            label.className = 'dlux-notifications__progress-label';
            label.textContent = (metadata.progress || 0) + '%';
            body.appendChild(progress);
            body.appendChild(label);
        }
        button.appendChild(body);
        return button;
    }

    function emptyText(root) {
        return root.dataset.emptyText || 'No notifications';
    }

    function notificationsEnabled(root) {
        return root && root.dataset.dluxNotificationsEnabled === 'true';
    }

    function applyPayload(root, payload) {
        renderList(root, payload.items || []);
        updateBadge(root, payload.unread_count || 0, payload.unread_level || 'info');
        updateSidebarSectionBadges(payload.section_counts || {});
    }

    function hasActiveProgress(payload) {
        return Boolean(payload && (payload.items || []).some(function (item) {
            return item.metadata && item.metadata.backup_progress && item.metadata.locked;
        }));
    }

    function rootHasActiveProgress(root) {
        return Boolean(root && root.querySelector(
            '[data-dlux-notification-item][data-backup-progress="true"][data-locked="true"]'
        ));
    }

    function renderList(root, items) {
        const list = root.querySelector('[data-dlux-notifications-list]');
        if (!list) {
            return;
        }
        list.textContent = '';
        if (!items.length) {
            const empty = document.createElement('div');
            empty.className = 'dlux-notifications__empty';
            empty.dataset.dluxNotificationsEmpty = 'true';
            empty.textContent = emptyText(root);
            list.appendChild(empty);
            return;
        }
        items.forEach(function (item) {
            list.appendChild(createItem(root, item));
        });
    }

    function refresh(root) {
        const url = root.dataset.listUrl;
        if (!url || !notificationsEnabled(root)) {
            return Promise.resolve();
        }
        return fetch(url, {
            cache: 'no-store',
            credentials: 'same-origin',
            headers: {'X-Requested-With': 'XMLHttpRequest'},
        }).then(function (response) {
            if (!response.ok) {
                throw new Error('Request failed');
            }
            return response.json();
        }).then(function (payload) {
            applyPayload(root, payload);
            return payload;
        }).catch(function () { return null; });
    }

    function refreshRoot(root) {
        if (root && typeof root.__dluxNotificationsRefresh === 'function') {
            return root.__dluxNotificationsRefresh();
        }
        return refresh(root);
    }

    function setOpen(root, open) {
        const panel = root.querySelector('[data-dlux-notifications-panel]');
        const trigger = root.querySelector('[data-dlux-notifications-toggle]');
        if (!panel || !trigger || panel.hidden === !open) {
            return;
        }
        panel.hidden = !open;
        trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
        root.__dluxPhoneOverlay?.changed();
        if (open) {
            refreshRoot(root);
        }
    }

    function showList(root) {
        const detail = root.querySelector('[data-dlux-notifications-detail]');
        const list = root.querySelector('[data-dlux-notifications-list]');
        if (detail) {
            detail.hidden = true;
        }
        if (list) {
            list.hidden = false;
        }
    }

    // A "Full" notice: every changed field with its old and new value.
    function fillChanges(box, item) {
        if (!box) {
            return;
        }
        let changes = [];
        try {
            changes = JSON.parse(item.dataset.changes || '[]') || [];
        } catch (error) {
            changes = [];
        }
        box.textContent = '';
        box.hidden = !changes.length;
        changes.forEach(function (change) {
            const label = document.createElement('dt');
            label.textContent = change.label;
            const values = document.createElement('dd');
            const before = document.createElement('del');
            before.textContent = change.old;
            const after = document.createElement('ins');
            after.textContent = change.new;
            [before, after].forEach(function (value) {
                value.dir = 'auto';
                values.appendChild(value);
            });
            box.appendChild(label);
            box.appendChild(values);
        });
    }

    function showDetail(root, item) {
        const detail = root.querySelector('[data-dlux-notifications-detail]');
        const list = root.querySelector('[data-dlux-notifications-list]');
        if (!detail || !list) {
            return;
        }
        list.hidden = true;
        detail.hidden = false;
        detail.dataset.currentId = item.dataset.id || '';
        detail.dataset.dismissUrl = item.dataset.dismissUrl || '';

        const title = detail.querySelector('[data-dlux-notifications-detail-title]');
        const message = detail.querySelector('[data-dlux-notifications-detail-message]');
        const origin = detail.querySelector('[data-dlux-notifications-detail-origin]');
        const link = detail.querySelector('[data-dlux-notifications-detail-link]');
        const dismiss = detail.querySelector('[data-dlux-notifications-dismiss]');
        const progress = detail.querySelector('[data-dlux-notifications-detail-progress]');
        if (title) {
            title.textContent = item.dataset.title || item.querySelector('.dlux-notifications__item-title')?.textContent || '';
        }
        if (message) {
            message.textContent = item.dataset.message || '';
        }
        fillChanges(detail.querySelector('[data-dlux-notifications-detail-changes]'), item);
        if (origin) {
            origin.textContent = item.dataset.origin || '';
        }
        if (link) {
            if (item.dataset.targetUrl) {
                link.hidden = false;
                link.href = item.dataset.targetUrl;
            } else {
                link.hidden = true;
                link.removeAttribute('href');
            }
        }
        if (dismiss) {
            dismiss.hidden = item.dataset.locked === 'true';
        }
        if (progress) {
            const value = Math.max(0, Math.min(parseInt(item.dataset.progress || '0', 10) || 0, 100));
            progress.hidden = item.dataset.backupProgress !== 'true';
            const bar = progress.querySelector('[data-dlux-notifications-detail-progress-bar]');
            const label = progress.querySelector('[data-dlux-notifications-detail-progress-label]');
            if (bar) bar.value = value;
            if (label) label.textContent = (item.dataset.progressMessage || '') + (item.dataset.progressMessage ? ' · ' : '') + value + '%';
        }

        if (item.dataset.readUrl && item.classList.contains('dlux-notifications__item--unread')) {
            postJSON(item.dataset.readUrl).then(function () {
                item.classList.remove('dlux-notifications__item--unread');
                refreshRoot(root);
            }).catch(function () {});
        }
    }

    document.addEventListener('DOMContentLoaded', function () {
        const roots = Array.from(document.querySelectorAll('[data-dlux-notifications]'));
        const groupsByUrl = new Map();
        roots.forEach(function (root) {
            const url = root.dataset.listUrl || '';
            if (!url) {
                return;
            }
            if (!groupsByUrl.has(url)) {
                groupsByUrl.set(url, { url: url, roots: [] });
            }
            groupsByUrl.get(url).roots.push(root);
        });
        const refreshGroups = Array.from(groupsByUrl.values());
        const refreshTimers = new Map();

        function groupEnabled(group) {
            return group.roots.some(notificationsEnabled);
        }

        function groupHasActiveProgress(group) {
            return group.roots.some(function (root) {
                return notificationsEnabled(root) && rootHasActiveProgress(root);
            });
        }

        function clearRefresh(group) {
            const current = refreshTimers.get(group);
            if (current) window.clearTimeout(current);
            refreshTimers.delete(group);
        }

        function refreshGroup(group) {
            const enabledRoots = group.roots.filter(notificationsEnabled);
            if (!group.url || !enabledRoots.length || document.hidden) {
                return Promise.resolve(null);
            }
            return fetch(group.url, {
                cache: 'no-store',
                credentials: 'same-origin',
                headers: {'X-Requested-With': 'XMLHttpRequest'},
            }).then(function (response) {
                if (!response.ok) {
                    throw new Error('Request failed');
                }
                return response.json();
            }).then(function (payload) {
                enabledRoots.forEach(function (root) {
                    applyPayload(root, payload);
                });
                return payload;
            }).catch(function () { return null; });
        }

        function scheduleProgressRefresh(group, delay) {
            clearRefresh(group);
            if (!groupEnabled(group) || !groupHasActiveProgress(group) || document.hidden) {
                return;
            }
            refreshTimers.set(group, window.setTimeout(function () {
                if (document.hidden) {
                    clearRefresh(group);
                    return;
                }
                refreshGroup(group).then(function (payload) {
                    if (hasActiveProgress(payload) || (payload === null && groupHasActiveProgress(group))) {
                        scheduleProgressRefresh(group, PROGRESS_REFRESH_MS);
                    } else {
                        clearRefresh(group);
                    }
                });
            }, delay));
        }

        function startGroupProgressRefresh(group, delay) {
            if (!groupEnabled(group) || !groupHasActiveProgress(group) || document.hidden || refreshTimers.get(group)) {
                return;
            }
            scheduleProgressRefresh(group, delay);
        }

        function refreshGroupAndMaybePoll(group) {
            return refreshGroup(group).then(function (payload) {
                if (hasActiveProgress(payload)) {
                    scheduleProgressRefresh(group, PROGRESS_REFRESH_MS);
                } else if (!groupHasActiveProgress(group)) {
                    clearRefresh(group);
                }
                return payload;
            });
        }

        refreshGroups.forEach(function (group) {
            group.roots.forEach(function (root) {
                root.__dluxNotificationsRefresh = function () {
                    return refreshGroupAndMaybePoll(group);
                };
            });
        });

        roots.forEach(function (root) {
            const trigger = root.querySelector('[data-dlux-notifications-toggle]');
            const readAll = root.querySelector('[data-dlux-notifications-read-all]');
            const clearAll = root.querySelector('[data-dlux-notifications-clear-all]');
            const back = root.querySelector('[data-dlux-notifications-back]');
            const dismiss = root.querySelector('[data-dlux-notifications-dismiss]');

            const panel = root.querySelector('[data-dlux-notifications-panel]');
            if (trigger && panel) {
                root.__dluxPhoneOverlay = window.DluxPhoneOverlays?.register({
                    element: root,
                    trigger: trigger,
                    isOpen: function () { return !panel.hidden; },
                    close: function () { setOpen(root, false); },
                });
            }

            if (trigger) {
                trigger.addEventListener('click', function (event) {
                    event.stopPropagation();
                    const panel = root.querySelector('[data-dlux-notifications-panel]');
                    setOpen(root, panel ? panel.hidden : true);
                });
            }

            root.addEventListener('click', function (event) {
                const item = event.target.closest('[data-dlux-notification-item]');
                if (item && root.contains(item)) {
                    showDetail(root, item);
                }
                event.stopPropagation();
            });

            if (readAll) {
                readAll.addEventListener('click', function (event) {
                    event.stopPropagation();
                    if (!root.dataset.readAllUrl) {
                        return;
                    }
                    postJSON(root.dataset.readAllUrl).then(function () {
                        refreshRoot(root);
                        showList(root);
                    }).catch(function () {});
                });
            }

            if (clearAll) {
                clearAll.addEventListener('click', function (event) {
                    event.stopPropagation();
                    if (!root.dataset.clearAllUrl) {
                        return;
                    }
                    postJSON(root.dataset.clearAllUrl).then(function () {
                        refreshRoot(root);
                        showList(root);
                    }).catch(function () {});
                });
            }

            if (back) {
                back.addEventListener('click', function () {
                    showList(root);
                });
            }

            if (dismiss) {
                dismiss.addEventListener('click', function () {
                    const detail = root.querySelector('[data-dlux-notifications-detail]');
                    const url = detail ? detail.dataset.dismissUrl : '';
                    if (!url) {
                        return;
                    }
                    postJSON(url).then(function () {
                        showList(root);
                        refreshRoot(root);
                    }).catch(function () {});
                });
            }
        });

        refreshGroups.forEach(function (group) {
            startGroupProgressRefresh(group, 0);
        });

        document.addEventListener('visibilitychange', function () {
            if (document.hidden) {
                refreshGroups.forEach(clearRefresh);
            } else {
                refreshGroups.forEach(function (group) {
                    startGroupProgressRefresh(group, 0);
                });
            }
        });

        document.addEventListener('click', function () {
            roots.forEach(function (root) {
                setOpen(root, false);
            });
        });

        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                roots.forEach(function (root) {
                    setOpen(root, false);
                });
            }
        });
    });
})();
