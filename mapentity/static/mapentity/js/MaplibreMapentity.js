if (!window.MapEntity) window.MapEntity = {};

document.addEventListener('DOMContentLoaded', function() {

    // Collapsible left module sidebar toggled via logo
    const sidebar = document.getElementById('entitylist');
    const sidebarToggle = document.getElementById('sidebar-toggle');
    if (sidebar && sidebarToggle) {
        if (typeof window.jQuery !== 'undefined') {
            window.jQuery('#entitylist .nav-link').tooltip({ placement: 'right', boundary: 'window' });
        }

        const updateSidebarTooltips = () => {
            if (typeof window.jQuery === 'undefined') return;
            const $links = window.jQuery('#entitylist .nav-link');
            const isCollapsed = sidebar.classList.contains('collapsed');
            if (isCollapsed) {
                $links.tooltip('enable');
            } else {
                $links.tooltip('hide').tooltip('disable');
            }
        };

        updateSidebarTooltips();

        const setSidebarCollapsed = (collapsed) => {
            const wasCollapsed = sidebar.classList.contains('collapsed');
            if (wasCollapsed === collapsed) return;
            sidebar.classList.toggle('collapsed', collapsed);
            sidebarToggle.setAttribute('aria-expanded', String(!collapsed));
            updateSidebarTooltips();

            // Resize map and layout after width transition completes
            setTimeout(() => {
                window.dispatchEvent(new Event('resize'));
                if (window.map && typeof window.map.getMap === 'function' && window.map.getMap()) {
                    window.map.getMap().resize();
                }
            }, 220);
        };

        sidebarToggle.addEventListener('click', function(e) {
            e.preventDefault();
            setSidebarCollapsed(!sidebar.classList.contains('collapsed'));
        });

        document.addEventListener('click', function(e) {
            if (sidebar.classList.contains('collapsed')) return;
            if (!sidebar.contains(e.target) && !sidebarToggle.contains(e.target)) {
                setSidebarCollapsed(true);
            }
        }, true);
    }

    // Mobile List/Detail <-> Map floating toggle
    const mobileViewname = document.body.dataset.viewname;
    if ((mobileViewname === 'list' || mobileViewname === 'detail') && !document.body.classList.contains('screamshot')) {
        const mobileMapEl = document.getElementById(mobileViewname === 'detail' ? 'detailmap' : 'mainmap');
        if (mobileMapEl) {
            const i18n = (window.MapEntity && window.MapEntity.i18n) || {};
            const mapLabel = i18n['Map'] || 'Map';
            const contentLabel = mobileViewname === 'detail'
                ? (i18n['Details'] || 'Details')
                : (i18n['List'] || 'List');
            const contentIcon = mobileViewname === 'detail' ? 'bi-file-text' : 'bi-list-ul';

            const toggleBtn = document.createElement('button');
            toggleBtn.type = 'button';
            toggleBtn.id = 'mobile-map-toggle';
            toggleBtn.setAttribute('aria-pressed', 'false');

            const updateMobileToggle = (isMapOpen) => {
                toggleBtn.setAttribute('aria-pressed', String(isMapOpen));
                toggleBtn.innerHTML = isMapOpen
                    ? `<i class="bi ${contentIcon}"></i><span>${contentLabel}</span>`
                    : `<i class="bi bi-map-fill"></i><span>${mapLabel}</span>`;
            };

            updateMobileToggle(false);
            document.body.appendChild(toggleBtn);

            let hasFittedMobileDetailMap = false;

            toggleBtn.addEventListener('click', () => {
                const isMapOpen = document.body.classList.toggle('mobile-map-open');
                updateMobileToggle(isMapOpen);

                requestAnimationFrame(() => {
                    window.dispatchEvent(new Event('resize'));
                    const mapInstance = window.map && typeof window.map.getMap === 'function' ? window.map.getMap() : null;
                    if (isMapOpen && mapInstance) {
                        mapInstance.resize();
                        if (mobileViewname === 'detail' && !hasFittedMobileDetailMap) {
                            hasFittedMobileDetailMap = true;
                            const rawExtent = mobileMapEl.getAttribute('data-mapextent');
                            if (rawExtent && rawExtent !== 'null') {
                                try {
                                    const parsedExtent = JSON.parse(rawExtent);
                                    if (Array.isArray(parsedExtent) && parsedExtent.length === 2 &&
                                        Array.isArray(parsedExtent[0]) && Array.isArray(parsedExtent[1])) {
                                        mapInstance.fitBounds(
                                            [[parsedExtent[0][1], parsedExtent[0][0]], [parsedExtent[1][1], parsedExtent[1][0]]],
                                            { padding: 40, maxZoom: 16, duration: 0, animate: false }
                                        );
                                    }
                                } catch (err) {}
                            }
                        }
                    }
                });
            });

            window.addEventListener('resize', () => {
                if (window.innerWidth >= 768 && document.body.classList.contains('mobile-map-open')) {
                    document.body.classList.remove('mobile-map-open');
                    updateMobileToggle(false);
                    const mapInstance = window.map && typeof window.map.getMap === 'function' ? window.map.getMap() : null;
                    if (mapInstance) {
                        mapInstance.resize();
                    }
                }
            });
        }
    }

    /**
     * Fills the maximum height of elements with the class .scrollable
     */
    function fillmax() {
        document.querySelectorAll('.scrollable').forEach(function(element) {
            if (element.closest('.details-panel') || element.closest('.form-left-panel')) {
                element.style.maxHeight = '';
                return;
            }
            if (window.innerWidth >= 992) {
                // Calculation of the available height for the panels
                const rect = element.getBoundingClientRect();
                const computedStyle = getComputedStyle(element);
                const marginTop = parseFloat(computedStyle.marginTop) || 0;
                const marginBottom = parseFloat(computedStyle.marginBottom) || 0;
                const height = window.innerHeight - rect.top - marginTop - marginBottom;
                element.style.maxHeight = height + 'px';
            } else {
                // Disable maximum height for small screens
                element.style.maxHeight = 'none';
            }
        });
    }

    // Call the fillmax function after a delay and on window resize
    setTimeout(fillmax, 0);
    window.addEventListener('resize', fillmax);

    // Top navigation tabs rendering
    const history = new MaplibreMapentityHistory();
    if (history) {
        window.MapEntity.currentHistory = history;
        history.render();
    }

    // Activate detail tab from URL query parameter (e.g. ?tab=attachments)
    const tabParam = new URLSearchParams(window.location.search).get('tab');
    if (tabParam) {
        const tabLink = document.querySelector(`.details-panel .nav-tabs a[href="#${CSS.escape(tabParam)}"]`);
        if (tabLink && window.jQuery) {
            window.jQuery(tabLink).tab('show');
        }
    }

    // Make success/information messages disappear automatically after a delay (pause on hover)
    const alertBox = document.querySelector('#alert-box');
    if (alertBox) {
        const alerts = alertBox.querySelectorAll('.alert');
        alerts.forEach(function(alert) {
            // Keep errors and warnings visible until explicitly dismissed
            if (alert.classList.contains('alert-danger') || alert.classList.contains('alert-warning')) {
                return;
            }
            let hideTimer = null;
            const scheduleHide = (delay) => {
                hideTimer = setTimeout(function() {
                    alert.style.transition = 'opacity 0.4s ease, transform 0.4s ease';
                    alert.style.opacity = '0';
                    alert.style.transform = 'translateY(-6px)';
                    setTimeout(function() {
                        alert.remove();
                    }, 400);
                }, delay);
            };
            alert.addEventListener('mouseenter', function() {
                if (hideTimer) {
                    clearTimeout(hideTimer);
                    hideTimer = null;
                }
            });
            alert.addEventListener('mouseleave', function() {
                scheduleHide(1500);
            });
            scheduleHide(4000);
        });
    }


    // Managing cancel buttons in forms
    const cancelButton = document.getElementById('button-id-cancel');
    if (cancelButton) {
        cancelButton.addEventListener('click', function() {
            window.history.go(-1);
        });
    }

    // Auto-display element management
    document.querySelectorAll('.autohide').forEach(function(element) {
        const parent = element.parentElement;
        if (parent) {
            parent.addEventListener('mouseenter', function() {
                element.classList.add('hover');
            });
            parent.addEventListener('mouseleave', function() {
                element.classList.remove('hover');
            });
        }
    });

    // Context Retrieval
    const bodyElement = document.body;
    const context = Object.assign({}, bodyElement.dataset);

    // Direct card initialization
    const mapId = context.viewname === 'detail' ? 'detailmap' : 'mainmap';
    const mapElement = document.getElementById(mapId);

    if (!mapElement) {
        console.warn(`Élément de carte '${mapId}' non trouvé`);
        return;
    }

    // card initialization

    const { BOUNDS, DEFAULT_CENTER, DEFAULT_ZOOM, SCALE, TILES, MAX_ZOOM } = window.SETTINGS.map.maplibreConfig;
    const bounds = [BOUNDS[0], BOUNDS[1]];

    const map = new MaplibreMap(mapId, DEFAULT_CENTER, DEFAULT_ZOOM, MAX_ZOOM, bounds, SCALE);
    window.map = map;
    const modelname = context.modelname;
    const objects_verbose_name = document.body.getAttribute('data-objectsname');
    const objectUrlTemplate = window.SETTINGS.urls.detail.replace(/modelname/g, modelname);
    const layerUrl = window.SETTINGS.urls.layer.replace(/modelname/g, modelname);
    const mvtUrl = window.SETTINGS.urls.mvt ? window.SETTINGS.urls.mvt.replace(/modelname/g, modelname) : undefined;
    const tilejsonUrl = window.SETTINGS.urls.tilejson ? window.SETTINGS.urls.tilejson.replace(/modelname/g, modelname) : undefined;
    const layerManager = new MaplibreLayerManager();
    const mapentityContext = new MaplibreMapentityContext(bounds, layerManager);

    let style = window.SETTINGS.map.styles[modelname] || window.SETTINGS.map.styles['others'];
    if (typeof style !== 'function') style = { ...style };
    let detailStyle = window.SETTINGS.map.styles.detail;
    if (typeof detailStyle !== 'function') detailStyle = { ...detailStyle };
    const nameHTML = '<span style="color:' + style['color'] + ';">&#x25A3;</span>&nbsp;' + objects_verbose_name;
    const category = gettext("Objects");
    const primaryKey = generateUniqueId();

    const objectsLayer = new MaplibreObjectsLayer(null, {
        objectUrl: props => objectUrlTemplate.replace('0', props.id),
        style,
        detailStyle,
        modelname: modelname,
        readonly: false,
        nameHTML : nameHTML,
        category: category,
        dataUrl: layerUrl,
        mvtUrl: mvtUrl,
        tilejsonUrl: tilejsonUrl,
        primaryKey: primaryKey,
        isLazy: false,
        displayPopup: true,
        isDetailView: context.viewname === 'detail',
    });

    const mapReadyEvent = new CustomEvent('entity:map:ready', {
        detail: {
            map: map,
            objectsLayer: objectsLayer,
            context: context,
            mapentityContext: mapentityContext,
            TILES : TILES,
            bounds : bounds,
            layerManager: layerManager,
            layerUrl : layerUrl,
            mvtUrl : mvtUrl,
            tilejsonUrl : tilejsonUrl,
        }
    });
    window.dispatchEvent(mapReadyEvent);

});
