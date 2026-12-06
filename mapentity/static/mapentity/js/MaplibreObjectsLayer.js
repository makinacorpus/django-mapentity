class MaplibreObjectsLayer {
    /**
     * @param geojson {Object} - GeoJSON Object
     * @param options {Object} - Configuration options
     */
    constructor(geojson, options = {}) {
        this._map = null;
        this._objects = {};
        this._current_objects = {};
        this.options = { ...options };
        this.boundsLayer = null;
        this.currentTooltip = null;
        this.currentPopup = null;
        this._track_objects = {};
        this.isLoaded = false; // New state for lazy loading
        this.dataUrl = options.dataUrl; // URL for lazy loading
        this.isLazy = options.isLazy;
        this.loading = false; // Loading state
        this.primaryKey = this.options.primaryKey;
        this.excludedIds = new Set(); // IDs to exclude from display (e.g., currently being edited)
        this._highlightLayers = [];
        this._hoveredMapPk = null;
        this._currentHighlightedPk = null;
        this._listenedLayers = new Set();
        this._canvasMouseLeaveSetup = false;
        this._hasPkFilter = false;

        // Get layer manager
        this.layerManager = MaplibreLayerManager.getInstance();
    }

    /**
     * Initialize the object layer on the map
     * @param map {maplibregl.Map} - Maplibre Map instance
     */
    initialize(map) {
        this._map = map;

        // Initialize the layer manager if not already done
        if (!this.layerManager.getMap()) {
            this.layerManager.initialize(map);
        }

        this._setupGlobalEvents();
    }

    /**
     * Configure global map events (independent of loaded layers)
     * @private
     */
    _setupGlobalEvents() {
        // Exclusion Management (to hide objects being edited)
        this._map.on('mapentity:exclude-features', (e) => {
            if (e.ids && Array.isArray(e.ids)) {
                e.ids.forEach(id => this.excludedIds.add(id));
                this._updateAllLayerFilters();
            }
        });

        this._map.on('mapentity:include-features', (e) => {
            if (e.ids && Array.isArray(e.ids)) {
                e.ids.forEach(id => this.excludedIds.delete(id));
                this._updateAllLayerFilters();
            }
        });
    }

    /**
     * Get all managed layer IDs (base layers + highlight layers)
     * @returns {Array<string>}
     * @private
     */
    _getAllManagedLayerIds() {
        const baseLayerIds = Object.values(this._current_objects).flat();
        const hlIds = (this._highlightLayers || []).map(hl => hl.layerId);
        return [...baseLayerIds, ...hlIds];
    }

    /**
     * Initialize events listener of the map for specific layers
     */
    setupLayerEvents() {
        const layersNames = this._getAllManagedLayerIds();

        if (!layersNames || layersNames.length === 0) return;

        if (!this._listenedLayers) {
            this._listenedLayers = new Set();
        }

        for (const layer of layersNames){
            if (!this._map.getLayer(layer)) continue;
            if (this._listenedLayers.has(layer)) continue;
            this._listenedLayers.add(layer);

            const onClick = (e) => this._onClick(e);
            const onMouseMove = (e) => this._onMouseMove(e);
            const onMouseLeave = (e) => this._onMouseLeave(e);
            this._map.on('click', layer, onClick);
            this._map.on('mousemove', layer, onMouseMove);
            this._map.on('mouseleave', layer, onMouseLeave);
        }

        if (!this._canvasMouseLeaveSetup && this._map) {
            this._canvasMouseLeaveSetup = true;
            this._map.getCanvas().addEventListener('mouseleave', () => {
                if (this._hoveredMapPk != null) {
                    this.highlight(this._hoveredMapPk, false);
                    this._hoveredMapPk = null;
                }
                if (this.currentTooltip) {
                    this.currentTooltip.remove();
                    this.currentTooltip = null;
                }
            });
        }
    }

    /**
     * Manages the map click event
     * @param e {Object} - Click event
     * @private
     */
    async _onClick(e) {
        if (!this.options.displayPopup) {
            return;
        }

        const features = this._map.queryRenderedFeatures(e.point);
        console.log("Features found on click:", features);

        // Exclude the Geoman features (sources starting with gm_, gm-, geoman_, geoman-)
        const nonGeomanFeatures = features.filter(f => {
            const source = f.source || '';
            return source !== 'geojson' && 
                   !source.startsWith('gm_') && 
                   !source.startsWith('gm-') && 
                   !source.startsWith('geoman_') && 
                   !source.startsWith('geoman-');
        });

        if (nonGeomanFeatures.length > 0) {
            const feature = nonGeomanFeatures[0];
            const featurePk = feature.id ?? feature.properties?.id;

            // Don't show popup for current object
            const currentPk = document.body.dataset.pk;
            if (currentPk && featurePk != null && String(featurePk) === String(currentPk)) {
                return;
            }

            if (this.options.displayPopup && featurePk != null) {
                var popup_content;
                try {
                    popup_content = await this.getPopupContent(this.options.modelname, featurePk);
                } catch (error) {
                    popup_content = gettext('Data unreachable');
                }
                new maplibregl.Popup().setLngLat(e.lngLat).setHTML(popup_content).addTo(this._map);

                if (this.currentPopup) {
                    this.currentPopup.remove();
                    this.currentPopup = null;
                }
            }
        }
    }

    /**
     * Manages mouse movement on the map
     * @param e {Object} - Move event
     * @private
     */
    _onMouseMove(e) {
        const feature = e.features && e.features[0];
        if (!feature) return;

        this._map.getCanvas().style.cursor = 'pointer';

        if (this.options.readonly) {
            return;
        }

        const featurePk = feature.id ?? feature.properties?.id;

        // Don't show tooltip or hover for current object in detail view
        const currentPk = document.body.dataset.pk;
        if (currentPk && featurePk != null && String(featurePk) === String(currentPk)) {
            return;
        }

        if (featurePk != null && this._hoveredMapPk !== featurePk) {
            if (this._hoveredMapPk != null) {
                this.highlight(this._hoveredMapPk, false);
            }
            this._hoveredMapPk = featurePk;
            this.highlight(featurePk, true);

            if (this.currentTooltip) {
                this.currentTooltip.remove();
                this.currentTooltip = null;
            }

            const name = feature.properties?.name;
            if (name && String(name).trim() !== '') {
                const coordinates = e.lngLat;
                const descriptionContent = String(name).trim();
                const description = `<div class="popup-content">${descriptionContent}</div>`;

                this.currentTooltip = new maplibregl.Popup({
                    closeButton: false,
                    closeOnClick: false,
                    className: 'custom-popup',
                    anchor: 'left',
                    offset: 10,
                });
                this.currentTooltip.setLngLat(coordinates).setHTML(description).addTo(this._map);
            }
        } else if (!this.currentTooltip) {
            const name = feature.properties?.name;
            if (name && String(name).trim() !== '') {
                const coordinates = e.lngLat;
                const descriptionContent = String(name).trim();
                const description = `<div class="popup-content">${descriptionContent}</div>`;

                this.currentTooltip = new maplibregl.Popup({
                    closeButton: false,
                    closeOnClick: false,
                    className: 'custom-popup',
                    anchor: 'left',
                    offset: 10,
                });
                this.currentTooltip.setLngLat(coordinates).setHTML(description).addTo(this._map);
            }
        }
    }


    /**
     * Manages the event of the mouse leaving the location of a feature
     * @param e {Object} - Movement event
     * @private
     */
    _onMouseLeave(e) {
        if (e && e.point) {
            const allLayers = this._getAllManagedLayerIds().filter(id => this._map.getLayer(id));
            const features = this._map.queryRenderedFeatures(e.point, { layers: allLayers });
            if (features.length > 0) {
                return;
            }
        }
        this._map.getCanvas().style.cursor = '';
        if (this._hoveredMapPk != null) {
            this.highlight(this._hoveredMapPk, false);
            this._hoveredMapPk = null;
        }
        if (this.currentTooltip) {
            this.currentTooltip.remove();
            this.currentTooltip = null;
        }
    }


    /**
     * Registers a lazy layer (without data) in the manager
     * @param name {string} - Layer name
     * @param category {string} - Layer category
     * @param labelHTML {string} - HTML label for display
     */
    registerLazyLayer(modelname, category, labelHTML, primaryKey, dataUrl) {
        // Register in the manager with a lazy status
        this.layerManager.registerLazyOverlay(
            category,
            primaryKey,
            modelname,
            dataUrl,
            labelHTML,
            (pk, visible) => this.toggleLazyLayer(pk, visible) // Callback for loading
        );
    }

    /**
     * Manages the toggle of a lazy layer (loading + display/hide)
     * @param primaryKey {string} - Layer primary key
     * @param visible {boolean} - Desired visibility
     * @returns {Promise<boolean>} - Load/toggle success
     */
    async toggleLazyLayer(primaryKey, visible = true) {

        this._map.on('layerManager:lazyLayerVisibilityChanged', (event) => {
            visible = event.visible;
            if (!visible && this.isLoaded) {
                const layerIds = this._current_objects[event.primaryKey];
                if (layerIds) {
                    this.layerManager.toggleLayer(layerIds, false);
                }
                return true;
            }
        })

        // If you want to display but not yet loaded, load first
        if (visible && !this.isLoaded) {
            try {
                if (this.options.tilejsonUrl) {
                    this.loadMVT(this.options.tilejsonUrl);
                } else if (this.dataUrl) {
                    await this.load(this.dataUrl);
                } else {
                    return false;
                }
                // After successful loading, display the layer
                const layerIds = this._current_objects[primaryKey];
                if (layerIds) {
                    this.layerManager.toggleLayer(layerIds, true);
                }
                return true;
            } catch (error) {
                console.error(`Failed to load data for ${this.options.name}:`, error);
                // Notify the layer manager of the failure to uncheck the box
                this.layerManager.notifyLoadingError(primaryKey);
                return false;
            }
        }

        // If already loaded, just do the normal toggle
        if (this.isLoaded) {
            const layerIds = this._current_objects[primaryKey];
            if (layerIds) {
                this.layerManager.toggleLayer(layerIds, visible);
                return true;
            }
        }

        return false;
    }

    /**
     * Load data from a URL
     * @param url {string} - GeoJSON data URL
     * @returns {Promise<void>}
     */
    async load(url) {
        if (this.loading) {
            console.warn("Loading in progress...");
            return;
        }
        console.debug("Loading data from URL: " + url);
        this.loading = true;

        try {
            const response = await fetch(url);
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }
            const data = await response.json();
            this.isLoaded = true;
            this.addData(data);
        } catch (error) {
            console.error("Could not load url '" + url + "'", error);
            throw error; // Retry so that toggleLazyLayer can handle the error
        }
    }

    /**
     * Loads an MVT layer (Vector Tiles) from a TileJSON URL
     * @param tilejsonUrl {string} - URL of the TileJSON endpoint (e.g.: /api/model/drf/models/tilejson)
     */
    loadMVT(tilejsonUrl) {
        if (!tilejsonUrl) {
            console.warn("TileJSON URL is undefined, falling back to GeoJSON");
            if (this.options.dataUrl) {
                this.load(this.options.dataUrl);
            }
            return;
        }
        if (this.loading) {
            console.warn("Loading already in progress...");
            return;
        }
        console.debug("Loading MVT from TileJSON: " + tilejsonUrl);
        this.loading = true;
        this._isMVT = true;

        const primaryKey = this.primaryKey;
        const sourceId = `source-${primaryKey}`;
        const layerIdBase = `layer-${primaryKey}`;
        const sourceLayer = this.options.modelname;

        // Add the vector-tile source via TileJSON (features carry native MVT IDs via django-vectortiles id_field)
        this._map.addSource(sourceId, {
            type: 'vector',
            url: window.location.origin + tilejsonUrl,
        });

        this._mvtSourceLayer = sourceLayer;

        // Styles
        const style = this.options.style;
        const isColorExpression = Array.isArray(style.color);
        const colorForParsing = isColorExpression ? (style.default_color || '#000000') : style.color;
        const rgba = parseColor(colorForParsing);
        const rgbaStr = isColorExpression ? style.color : (rgba ? `rgba(${rgba[0]},${rgba[1]},${rgba[2]},${rgba[3]})` : colorForParsing);
        const baseFillOpacity = style.fillOpacity ?? 0.7;
        const baseStrokeOpacity = style.opacity ?? 1.0;
        const baseLineLayerOpacity = style['line-layer-opacity'] ?? baseStrokeOpacity;
        const strokeColor = style.color;
        const strokeWidth = style.weight ?? 5;

        const detailStyle = this.options.detailStyle || {};
        const dimFactor = this.options.isDetailView ? (detailStyle.othersOpacityFactor ?? 0.6) : 1.0;
        const fillOpacity = this._applyDimFactor(baseFillOpacity, dimFactor, 0.25);
        const strokeOpacity = this._applyDimFactor(baseStrokeOpacity, dimFactor, 0.45);
        const lineLayerOpacity = this._applyDimFactor(baseLineLayerOpacity, dimFactor, 0.45);

        const isDetailColorExpression = Array.isArray(detailStyle.color);
        const detailColorForParsing = isDetailColorExpression ? (detailStyle.default_color || '#FF5E00') : (detailStyle.color || '#FF5E00');
        const detailColor = isDetailColorExpression ? detailStyle.color : (detailStyle.color || '#FF5E00');
        const detailRgba = parseColor(detailColorForParsing);
        const detailRgbaStr = isDetailColorExpression ? detailStyle.color : (detailRgba ? `rgba(${detailRgba[0]},${detailRgba[1]},${detailRgba[2]},${detailRgba[3]})` : detailColorForParsing);

        const layerIds = [];

        // Add layers for all geometry types (we don't know the types in advance with MVT)
        layerIds.push(this._addPointLayer(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeOpacity, strokeWidth, detailRgbaStr, detailColor, sourceLayer, dimFactor));
        layerIds.push(this._addLineLayer(layerIdBase, sourceId, strokeColor, strokeWidth, lineLayerOpacity, detailColor, sourceLayer));
        layerIds.push(...this._addPolygonLayers(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeWidth, strokeOpacity, detailRgbaStr, detailColor, sourceLayer, baseFillOpacity, baseStrokeOpacity));

        // Save layers
        this._current_objects[primaryKey] = layerIds;

        // Add highlight layers (keep un-dimmed opacity on hover)
        this._addHighlightLayers(layerIdBase, sourceId, strokeWidth, baseFillOpacity, baseStrokeOpacity, sourceLayer, baseLineLayerOpacity);

        // Store basic geometric filters for each MVT layer
        // to be able to reuse them during filtering by PKs
        this._mvtBaseFilters = {};
        for (const layerId of layerIds) {
            if (this._map.getLayer(layerId)) {
                this._mvtBaseFilters[layerId] = this._map.getFilter(layerId);
            }
        }

        this.isLoaded = true;
        this.loading = false;

        // Register with the layer manager
        if (!this.isLazy) {
            this.layerManager.registerOverlay(this.options.category, primaryKey, layerIds, this.options.nameHTML);
        }

        // Add event listeners on the created layers
        this.setupLayerEvents();
    }

    /**
     * Add GeoJSON data
     * @param geojson {Object} - GeoJSON data
     */
    addData(geojson) {
        const dataId = this.primaryKey;
        this._objects[dataId] = geojson;

        if (geojson.type === "Feature") {
            this.addLayer(geojson, dataId, true, true);
            this.boundsLayer = calculateBounds(geojson);
            if (this.boundsLayer) {
                this._map.fitBounds(this.boundsLayer, {
                    maxZoom: 16,
                    padding: 50,
                    duration: 0,
                    animate: false
                });
            }
        } else {
            this.addLayer(geojson, dataId);
        }
    }

    /**
     * Add a layer to the map
     * @param geojson {Object} - GeoJSON data
     * @param pk {string} - Primary key
     * @param detailStatus {boolean} - Detailed mode
     * @param readonly {boolean} - Read-only mode
     */
    addLayer(geojson, pk, detailStatus = false, readonly = false) {
        const primaryKey = pk;
        const foundTypes = new Set();

        // Analysis of geometry types
        if (geojson.type === "Feature") {
            if (!geojson.id && geojson.properties?.id) {
                geojson.id = geojson.properties.id;
            }
            this._analyzeGeometryTypes(geojson.geometry, foundTypes);
        } else if (geojson.type === "FeatureCollection") {
            geojson.features.forEach(feature => {
                if (!feature.id && feature.properties?.id) {
                    feature.id = feature.properties.id;
                }
                this._analyzeGeometryTypes(feature.geometry, foundTypes);
            });
        }

        const layerIdBase = `layer-${primaryKey}`;
        const sourceId = `source-${primaryKey}`;
        const isReadonly = readonly || this.options.readonly;
        this.options.readonly = isReadonly;

        this._map.addSource(sourceId, {
            type: 'geojson',
            data: geojson,
        });

        // Styles
        const style = detailStatus ? this.options.detailStyle : this.options.style;
        const isColorExpression = Array.isArray(style.color);
        const colorForParsing = isColorExpression ? (style.default_color || '#000000') : style.color;
        const rgba = parseColor(colorForParsing);
        const rgbaStr = isColorExpression ? style.color : (rgba ? `rgba(${rgba[0]},${rgba[1]},${rgba[2]},${rgba[3]})` : colorForParsing);
        const baseFillOpacity = style.fillOpacity ?? 0.7;
        const baseStrokeOpacity = style.opacity ?? 1.0;
        const baseLineLayerOpacity = style['line-layer-opacity'] ?? baseStrokeOpacity;
        const strokeColor = style.color;
        const strokeWidth = style.weight ?? 5;

        // Detail styles for 'selected' state
        const detailStyle = this.options.detailStyle || {};
        const dimFactor = (!detailStatus && this.options.isDetailView) ? (detailStyle.othersOpacityFactor ?? 0.6) : 1.0;
        const fillOpacity = this._applyDimFactor(baseFillOpacity, dimFactor, 0.25);
        const strokeOpacity = this._applyDimFactor(baseStrokeOpacity, dimFactor, 0.45);
        const lineLayerOpacity = this._applyDimFactor(baseLineLayerOpacity, dimFactor, 0.45);

        const isDetailColorExpression = Array.isArray(detailStyle.color);
        const detailColorForParsing = isDetailColorExpression ? (detailStyle.default_color || '#FF5E00') : (detailStyle.color || '#FF5E00');
        const detailColor = isDetailColorExpression ? detailStyle.color : (detailStyle.color || '#FF5E00');
        const detailRgba = parseColor(detailColorForParsing);
        const detailRgbaStr = isDetailColorExpression ? detailStyle.color : (detailRgba ? `rgba(${detailRgba[0]},${detailRgba[1]},${detailRgba[2]},${detailRgba[3]})` : detailColorForParsing);

        const layerIds = [];

        // Add layers according to geometry types
        if (foundTypes.has("Point") || foundTypes.has("MultiPoint")) {
            layerIds.push(this._addPointLayer(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeOpacity, strokeWidth, detailRgbaStr, detailColor, undefined, dimFactor));
        }

        if (foundTypes.has("LineString") || foundTypes.has("MultiLineString")) {
            layerIds.push(this._addLineLayer(layerIdBase, sourceId, strokeColor, strokeWidth, lineLayerOpacity, detailColor, undefined));
            // In detail mode, add green (start) and red (arrival) markers and arrows
            if (detailStatus) {
                this._addLineEndpointMarkers(geojson);
                this._addLineArrowLayer(layerIdBase, sourceId, isColorExpression ? colorForParsing : strokeColor);
            }
        }

        if (foundTypes.has("Polygon") || foundTypes.has("MultiPolygon")) {
            layerIds.push(...this._addPolygonLayers(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeWidth, strokeOpacity, detailRgbaStr, detailColor, undefined, baseFillOpacity, baseStrokeOpacity));
        }

        // Save layers
        this._current_objects[primaryKey] = layerIds;

        // Add highlight layers
        this._addHighlightLayers(layerIdBase, sourceId, strokeWidth, baseFillOpacity, baseStrokeOpacity, undefined, baseLineLayerOpacity);

        // Register with the layer manager (only if not already lazy)
        if(this.isLoaded && !this.isLazy) {
            this.layerManager.registerOverlay(this.options.category, primaryKey, layerIds, this.options.nameHTML);
        }

        // Add event listeners on the created layers
        this.setupLayerEvents();
    }

    /**
     * Analyzes geometry types
     * @param geometry {Object} - GeoJSON geometry
     * @param foundTypes {Set} - Set of found types
     * @private
     */
    _analyzeGeometryTypes(geometry, foundTypes) {
        if (!geometry) return;

        if (geometry.type === "GeometryCollection" && geometry.geometries) {
            geometry.geometries.forEach(g => {
                if (g.type) foundTypes.add(g.type);
            });
        } else if (geometry.type) {
            foundTypes.add(geometry.type);
        }
    }

    /**
     * Scales an opacity value by a dimming factor, preserving a minimum visibility floor unless factor is 0.
     * @param opacity {number}
     * @param factor {number}
     * @param minOpacity {number}
     * @returns {number}
     * @private
     */
    _applyDimFactor(opacity, factor, minOpacity = 0.15) {
        if (factor === 0) return 0;
        if (factor >= 1) return opacity;
        return Math.max(opacity * factor, Math.min(opacity, minOpacity));
    }

    /**
     * Excludes specific feature IDs from this layer only (without affecting other layers on the map).
     * @param ids {Array<string|number>}
     */
    excludeFeatures(ids) {
        if (ids && Array.isArray(ids)) {
            ids.forEach(id => this.excludedIds.add(id));
            this._updateAllLayerFilters();
        }
    }

    /**
     * Re-includes previously excluded feature IDs on this layer.
     * @param ids {Array<string|number>}
     */
    includeFeatures(ids) {
        if (ids && Array.isArray(ids)) {
            ids.forEach(id => this.excludedIds.delete(id));
            this._updateAllLayerFilters();
        }
    }

    /**
     * Normalizes a feature primary key to a number when numeric (matching native integer MVT feature IDs).
     * @param primaryKey {string|number}
     * @returns {number|string|null}
     * @private
     */
    _normalizeFeatureId(primaryKey) {
        if (primaryKey == null) {
            return null;
        }
        const str = String(primaryKey).trim();
        if (str === '') {
            return null;
        }
        const numPk = Number(str);
        return !Number.isNaN(numPk) ? numPk : primaryKey;
    }

    /**
     * Constructs the complete filter by combining the base filter and exclusions
     * @param baseFilter {Array} - Base filter
     * @returns {Array} - Complete filter
     * @private
     */
    _buildFilter(baseFilter) {
        if (this.excludedIds.size === 0) {
            return baseFilter;
        }

        const normalizedIds = [...new Set(
            Array.from(this.excludedIds)
                .map(id => this._normalizeFeatureId(id))
                .filter(id => id != null)
        )];
        if (normalizedIds.length === 0) {
            return baseFilter;
        }

        let excludeFilter;
        if (this._isMVT && normalizedIds.every(id => Number.isInteger(id))) {
            excludeFilter = ['match', ['id'], normalizedIds, false, true];
        } else {
            // Convert all IDs to unique strings to avoid mixed-type and duplicate errors in 'match'
            const excludedIdsStrings = [...new Set(normalizedIds.map(id => String(id)))];
            excludeFilter = ['match', ['to-string', ['id']], excludedIdsStrings, false, true];
        }

        if (!baseFilter) {
            return excludeFilter;
        }

        // If the base filter is already 'all', we just add the exclusion
        if (baseFilter[0] === 'all') {
            return [...baseFilter, excludeFilter];
        }

        return ['all', baseFilter, excludeFilter];
    }

    /**
     * Updates the filters of all managed layers to reflect exclusions
     * @private
     */
    _updateAllLayerFilters() {
        Object.values(this._current_objects).flat().forEach(layerId => {
            if (!this._map.getLayer(layerId)) return;

            const currentFilter = this._map.getFilter(layerId);
            let baseFilter = currentFilter;

            // Attempt to recover the base filter (without the previous exclusion)
            if (Array.isArray(currentFilter) && currentFilter[0] === 'all') {
                const last = currentFilter[currentFilter.length - 1];

                // Exclusion clause detection
                // 1. Old format !in
                // 2. Exclusion match (maps matched IDs to false, otherwise true)
                const isMatchExclude = Array.isArray(last) &&
                                       last[0] === 'match' &&
                                       last[3] === false &&
                                       last[4] === true &&
                                       Array.isArray(last[1]) &&
                                       (last[1][0] === 'id' || last[1][1] === 'id' || last[1][0] === 'to-string');
                const isExcludeFilter = (Array.isArray(last) && last[0] === '!in' && Array.isArray(last[1]) && last[1][1] === 'id') ||
                                        isMatchExclude;

                if (isExcludeFilter) {
                    // We are just removing the last element that matches our exclusion filter
                    baseFilter = currentFilter.slice(0, -1);

                    // If the result is ['all', singleFilter], MapLibre accepts it.
                    // But if baseFilter becomes ['all'], it is invalid.
                    if (baseFilter.length === 1) baseFilter = null;
                }
            }

            const newFilter = this._buildFilter(baseFilter);

            try {
                this._map.setFilter(layerId, newFilter);
            } catch (e) {
                console.warn(`Could not update filter on layer ${layerId}`, e);
            }
        });

        // Update highlight layers with exclusion filters
        if (this._highlightLayers) {
            for (const hl of this._highlightLayers) {
                if (!this._map.getLayer(hl.layerId)) continue;
                if (this._currentHighlightedPk != null && !this.excludedIds.has(String(this._currentHighlightedPk)) && !this.excludedIds.has(Number(this._currentHighlightedPk))) {
                    const idFilter = this._buildIdFilter(this._currentHighlightedPk);
                    this._map.setFilter(hl.layerId, this._buildFilter(['all', hl.baseGeomFilter, idFilter]));
                } else {
                    this._map.setFilter(hl.layerId, this._buildFilter(['all', hl.baseGeomFilter, ['==', ['id'], -1]]));
                }
            }
        }
        if (this._currentHighlightedPk != null && (this.excludedIds.has(String(this._currentHighlightedPk)) || this.excludedIds.has(Number(this._currentHighlightedPk)))) {
            this.highlight(this._currentHighlightedPk, false);
        }
    }

    /**
     * Add a layer of points
     * @param layerIdBase {string} - Base layer ID
     * @param sourceId {string} - Source ID
     * @param rgbaStr {string} - RGBA color
     * @param strokeColor {string} - Stroke color
     * @param fillOpacity {number} - Fill opacity
     * @param strokeOpacity {number} - Stroke opacity
     * @param strokeWidth {number} - Stroke width
     * @returns {string} - Created layer ID
     * @private
     */
    _addPointLayer(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeOpacity, strokeWidth, detailRgbaStr, detailStrokeColor, sourceLayer, dimFactor = 1.0) {
        const layerId = `${layerIdBase}-points`;
        const style = this.options.style || {};
        const detailStyle = this.options.detailStyle || {};

        const pointRadius = style.pointRadius ?? style.radius ?? 8;
        const hoveredPointRadius = style.hoveredPointRadius ?? (pointRadius + 2);
        const detailPointRadius = detailStyle.pointRadius ?? detailStyle.radius ?? pointRadius;

        const pointStrokeWidth = style.pointWeight ?? 2;
        const hoveredPointStrokeWidth = pointStrokeWidth + 1;
        const detailPointStrokeWidth = detailStyle.pointWeight ?? pointStrokeWidth;

        const basePointFillOpacity = style.pointFillOpacity ?? 0.3;
        const pointFillOpacity = this._applyDimFactor(basePointFillOpacity, dimFactor, 0.2);
        const hoveredPointFillOpacity = style.pointHoverFillOpacity ?? 0.5;
        const detailPointFillOpacity = detailStyle.pointFillOpacity ?? 0.4;

        const basePointStrokeOpacity = style.pointOpacity ?? style.pointStrokeOpacity ?? 1.0;
        const pointStrokeOpacity = this._applyDimFactor(basePointStrokeOpacity, dimFactor, 0.45);
        const detailPointStrokeOpacity = detailStyle.pointOpacity ?? detailStyle.pointStrokeOpacity ?? 1.0;

        const layerDef = {
            id: layerId,
            type: 'circle',
            source: sourceId,
        };
        if (sourceLayer) layerDef['source-layer'] = sourceLayer;
        Object.assign(layerDef, {
            filter: this._buildFilter(['any',
                ['==', ['geometry-type'], 'Point'],
                ['==', ['geometry-type'], 'MultiPoint']
            ]),
            paint: {
                'circle-color': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    '#FF0000',
                    ['boolean', ['feature-state', 'selected'], false],
                    detailRgbaStr,
                    rgbaStr
                ],
                'circle-opacity': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredPointFillOpacity,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailPointFillOpacity,
                    pointFillOpacity
                ],
                'circle-stroke-color': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    '#FF0000',
                    ['boolean', ['feature-state', 'selected'], false],
                    detailStrokeColor,
                    strokeColor
                ],
                'circle-stroke-opacity': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    1.0,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailPointStrokeOpacity,
                    pointStrokeOpacity
                ],
                'circle-stroke-width': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredPointStrokeWidth,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailPointStrokeWidth,
                    pointStrokeWidth
                ],
                'circle-radius': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredPointRadius,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailPointRadius,
                    pointRadius
                ]
            }
        });
        this._map.addLayer(layerDef);
        return layerId;
    }


    /**
     * Add a layer of lines
     * @param layerIdBase {string} - Base layer ID
     * @param sourceId {string} - Source ID
     * @param strokeColor {string} - Line color
     * @param strokeWidth {number} - Line width
     * @param lineLayerOpacity {number} - Line layer opacity
     * @returns {string} - Created layer ID
     * @private
     */
    _addLineLayer(layerIdBase, sourceId, strokeColor, strokeWidth, lineLayerOpacity = 1.0, detailColor, sourceLayer) {
        const layerId = `${layerIdBase}-lines`;
        // Increase in width on hover (in pixels)
        const hoverExtra = 2;
        const hoveredWidth = strokeWidth + hoverExtra;
        const detailStyle = this.options.detailStyle || {};
        const detailWidth = detailStyle.weight ?? strokeWidth;

        const layerDef = {
            id: layerId,
            type: 'line',
            source: sourceId,
        };
        if (sourceLayer) layerDef['source-layer'] = sourceLayer;
        Object.assign(layerDef, {
            layout: {
                'line-join': 'round',
                'line-cap': 'round'
            },
            filter: this._buildFilter(['any',
                ['==', ['geometry-type'], 'LineString'],
                ['==', ['geometry-type'], 'MultiLineString']
            ]),
            paint: {
                'line-color': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    '#FF0000',
                    ['boolean', ['feature-state', 'selected'], false],
                    detailColor,
                    strokeColor
                ],
                'line-width': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredWidth,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailWidth,
                    strokeWidth
                ],
                'line-layer-opacity': lineLayerOpacity
            }
        });
        this._map.addLayer(layerDef);
        return layerId;
    }

    /**
     * Add an arrow layer along the lines (detail mode only).
     * @param {string} layerIdBase - Base layer ID
     * @param {string} sourceId - Source ID
     * @param {string} strokeColor - Arrow color
     * @private
     */
    _addLineArrowLayer(layerIdBase, sourceId, strokeColor) {
        const arrowImageId = 'mapentity-arrow';
        const layerId = `${layerIdBase}-arrows`;
        const markersBase = (window.SETTINGS ? window.SETTINGS.urls.static : '/static/') + 'mapentity/markers/';

        const addArrowLayer = () => {
            this._map.addLayer({
                id: layerId,
                type: 'symbol',
                source: sourceId,
                filter: ['any',
                    ['==', ['geometry-type'], 'LineString'],
                    ['==', ['geometry-type'], 'MultiLineString']
                ],
                layout: {
                    'symbol-placement': 'line',
                    'symbol-spacing': 100,
                    'icon-image': arrowImageId,
                    'icon-size': 0.7,
                    'icon-allow-overlap': true,
                    'icon-rotation-alignment': 'map',
                },
            });
        };

        if (this._map.hasImage(arrowImageId)) {
            addArrowLayer();
        } else {
            fetch(markersBase + 'arrow.svg')
                .then(r => r.text())
                .then(svgText => {
                    const coloredSvg = svgText.replace('__COLOR__', strokeColor);
                    const img = new Image(20, 20);
                    img.onload = () => {
                        if (!this._map.hasImage(arrowImageId)) {
                            this._map.addImage(arrowImageId, img);
                        }
                        addArrowLayer();
                    };
                    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(coloredSvg);
                });
        }
    }

    /**
     * Add green (start) and red (end) DOM markers to the ends of the lines.
     * Used in detail mode only.
     * @param {Object} geojson - GeoJSON data (Feature or FeatureCollection)
     * @private
     */
    _addLineEndpointMarkers(geojson) {
        const features = geojson.type === "FeatureCollection" ? geojson.features : [geojson];
        for (const feature of features) {
            const geom = feature.geometry;
            if (!geom) continue;

            let startCoord = null;
            let endCoord = null;

            if (geom.type === "LineString" && geom.coordinates.length >= 2) {
                startCoord = geom.coordinates[0];
                endCoord = geom.coordinates[geom.coordinates.length - 1];
            } else if (geom.type === "MultiLineString" && geom.coordinates.length > 0) {
                const firstLine = geom.coordinates[0];
                const lastLine = geom.coordinates[geom.coordinates.length - 1];
                if (firstLine && firstLine.length > 0) startCoord = firstLine[0];
                if (lastLine && lastLine.length > 0) endCoord = lastLine[lastLine.length - 1];
            } else {
                continue;
            }

            if (startCoord) this._createEndpointMarker(startCoord, '#28a745');
            if (endCoord) this._createEndpointMarker(endCoord, '#dc3545');
        }
    }

    /**
     * Creates a standard map image marker (pin) at a given position.
     * @param {Array} lngLat - [lng, lat] coordinates
     * @param {string} color - CSS color of the marker
     * @private
     */
    _createEndpointMarker(lngLat, color) {
        const el = document.createElement('div');
        el.style.pointerEvents = 'none';

        const markersBase = (window.SETTINGS ? window.SETTINGS.urls.static : '/static/') + 'mapentity/markers/';
        fetch(markersBase + 'pin.svg')
            .then(r => r.text())
            .then(svg => {
                el.innerHTML = svg.replace('__COLOR__', color);
                new maplibregl.Marker({ element: el, anchor: 'bottom' })
                    .setLngLat(lngLat)
                    .addTo(this._map);
            });
    }

    /**
     * Add polygon layers (fill + outline)
     * @param layerIdBase {string} - Layer ID base
     * @param sourceId {string} - Source ID
     * @param rgbaStr {string} - RGBA color
     * @param strokeColor {string} - Outline color
     * @param fillOpacity {number} - Fill opacity
     * @param strokeWidth {number} - Outline width
     * @param strokeOpacity {number} - Outline opacity
     * @returns {Array<string>} - Created layer IDs
     * @private
     */
    _addPolygonLayers(layerIdBase, sourceId, rgbaStr, strokeColor, fillOpacity, strokeWidth, strokeOpacity, detailRgbaStr, detailStrokeColor, sourceLayer, baseFillOpacity = fillOpacity, baseStrokeOpacity = strokeOpacity) {
        const fillLayerId = `${layerIdBase}-polygon-fill`;
        const strokeLayerId = `${layerIdBase}-polygon-stroke`;

        // Visualizations on hover
        const hoveredStrokeWidth = strokeWidth + 2;
        const hoveredFillOpacity = Math.min((baseFillOpacity ?? 0.7) + 0.15, 1);
        const detailStyle = this.options.detailStyle || {};
        const detailFillOpacity = detailStyle.fillOpacity ?? baseFillOpacity;
        const detailStrokeWidth = detailStyle.weight ?? strokeWidth;
        const detailStrokeOpacity = detailStyle.opacity ?? baseStrokeOpacity;

        // Fill layer
        const fillDef = {
            id: fillLayerId,
            type: 'fill',
            source: sourceId,
        };
        if (sourceLayer) fillDef['source-layer'] = sourceLayer;
        Object.assign(fillDef, {
            filter: this._buildFilter(['any',
                ['==', ['geometry-type'], 'Polygon'],
                ['==', ['geometry-type'], 'MultiPolygon']
            ]),
            paint: {
                'fill-color': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    '#FF0000',
                    ['boolean', ['feature-state', 'selected'], false],
                    detailRgbaStr,
                    rgbaStr
                ],
                'fill-opacity': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredFillOpacity,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailFillOpacity,
                    fillOpacity
                ]
            }
        });
        this._map.addLayer(fillDef);

        // Outline layer
        const strokeDef = {
            id: strokeLayerId,
            type: 'line',
            source: sourceId,
        };
        if (sourceLayer) strokeDef['source-layer'] = sourceLayer;
        Object.assign(strokeDef, {
            layout: {
                'line-join': 'round',
                'line-cap': 'round'
            },
            filter: this._buildFilter(['any',
                ['==', ['geometry-type'], 'Polygon'],
                ['==', ['geometry-type'], 'MultiPolygon']
            ]),
            paint: {
                'line-color': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    '#FF0000',
                    ['boolean', ['feature-state', 'selected'], false],
                    detailStrokeColor,
                    strokeColor
                ],
                'line-width': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    hoveredStrokeWidth,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailStrokeWidth,
                    strokeWidth
                ],
                'line-opacity': [
                    'case',
                    ['boolean', ['feature-state', 'hover'], false],
                    baseStrokeOpacity,
                    ['boolean', ['feature-state', 'selected'], false],
                    detailStrokeOpacity,
                    strokeOpacity
                ]
            }
        });
        this._map.addLayer(strokeDef);

        return [fillLayerId, strokeLayerId];
    }

    /**
     * Add highlight overlay layers for bringing hovered features to top
     * @param layerIdBase {string} - Base layer ID
     * @param sourceId {string} - Source ID
     * @param strokeWidth {number} - Default stroke width
     * @param fillOpacity {number} - Default fill opacity
     * @param strokeOpacity {number} - Default stroke opacity
     * @param sourceLayer {string} - Source layer name (for vector tiles)
     * @param lineLayerOpacity {number} - Default line layer opacity
     * @private
     */
    _addHighlightLayers(layerIdBase, sourceId, strokeWidth = 5, fillOpacity = 0.7, strokeOpacity = 1.0, sourceLayer = undefined, lineLayerOpacity = strokeOpacity) {
        if (!this._highlightLayers) {
            this._highlightLayers = [];
        }

        const hoveredStrokeWidth = strokeWidth + 2;
        const hoveredFillOpacity = Math.min((fillOpacity ?? 0.7) + 0.15, 1);

        // 1. Polygon Fill Highlight Layer
        const polyFillId = `${layerIdBase}-highlight-polygon-fill`;
        const polyGeomFilter = ['any',
            ['==', ['geometry-type'], 'Polygon'],
            ['==', ['geometry-type'], 'MultiPolygon']
        ];
        if (!this._map.getLayer(polyFillId)) {
            const def = {
                id: polyFillId,
                type: 'fill',
                source: sourceId,
                filter: this._buildFilter(['all', polyGeomFilter, ['==', ['id'], -1]]),
                paint: {
                    'fill-color': '#FF0000',
                    'fill-opacity': hoveredFillOpacity,
                }
            };
            if (sourceLayer) def['source-layer'] = sourceLayer;
            this._map.addLayer(def);
            this._highlightLayers.push({ layerId: polyFillId, baseGeomFilter: polyGeomFilter });
        }

        // 2. Polygon Stroke Highlight Layer
        const polyStrokeId = `${layerIdBase}-highlight-polygon-stroke`;
        if (!this._map.getLayer(polyStrokeId)) {
            const def = {
                id: polyStrokeId,
                type: 'line',
                source: sourceId,
                layout: {
                    'line-join': 'round',
                    'line-cap': 'round'
                },
                filter: this._buildFilter(['all', polyGeomFilter, ['==', ['id'], -1]]),
                paint: {
                    'line-color': '#FF0000',
                    'line-width': hoveredStrokeWidth,
                    'line-opacity': strokeOpacity,
                }
            };
            if (sourceLayer) def['source-layer'] = sourceLayer;
            this._map.addLayer(def);
            this._highlightLayers.push({ layerId: polyStrokeId, baseGeomFilter: polyGeomFilter });
        }

        // 3. Line Highlight Layer
        const lineId = `${layerIdBase}-highlight-lines`;
        const lineGeomFilter = ['any',
            ['==', ['geometry-type'], 'LineString'],
            ['==', ['geometry-type'], 'MultiLineString']
        ];
        if (!this._map.getLayer(lineId)) {
            const def = {
                id: lineId,
                type: 'line',
                source: sourceId,
                layout: {
                    'line-join': 'round',
                    'line-cap': 'round'
                },
                filter: this._buildFilter(['all', lineGeomFilter, ['==', ['id'], -1]]),
                paint: {
                    'line-color': '#FF0000',
                    'line-width': hoveredStrokeWidth,
                    'line-layer-opacity': lineLayerOpacity,
                }
            };
            if (sourceLayer) def['source-layer'] = sourceLayer;
            this._map.addLayer(def);
            this._highlightLayers.push({ layerId: lineId, baseGeomFilter: lineGeomFilter });
        }

        // 4. Points Highlight Layer
        const pointId = `${layerIdBase}-highlight-points`;
        const pointGeomFilter = ['any',
            ['==', ['geometry-type'], 'Point'],
            ['==', ['geometry-type'], 'MultiPoint']
        ];
        const style = this.options.style || {};
        const pointStrokeWidth = style.pointWeight ?? 2;
        const hoveredPointStrokeWidth = pointStrokeWidth + 1;
        const hoveredPointRadius = (style.pointRadius ?? style.radius ?? 8) + 2;
        const hoveredPointFillOpacity = style.pointHoverFillOpacity ?? 0.5;

        if (!this._map.getLayer(pointId)) {
            const def = {
                id: pointId,
                type: 'circle',
                source: sourceId,
                filter: this._buildFilter(['all', pointGeomFilter, ['==', ['id'], -1]]),
                paint: {
                    'circle-color': '#FF0000',
                    'circle-opacity': hoveredPointFillOpacity,
                    'circle-stroke-color': '#FF0000',
                    'circle-stroke-opacity': 1.0,
                    'circle-stroke-width': hoveredPointStrokeWidth,
                    'circle-radius': hoveredPointRadius,
                }
            };
            if (sourceLayer) def['source-layer'] = sourceLayer;
            this._map.addLayer(def);
            this._highlightLayers.push({ layerId: pointId, baseGeomFilter: pointGeomFilter });
        }
    }

    /**
     * Highlights an object
     * @param primaryKey {string|number} - Primary key
     * @param on {boolean} - Enable/disable
     */
    highlight(primaryKey, on = true) {
        if (this.options.readonly) {
            return;
        }

        if (primaryKey == null) {
            return;
        }

        if (on) {
            if (this._currentHighlightedPk != null && this._currentHighlightedPk !== primaryKey) {
                this._setHighlightState(this._currentHighlightedPk, false);
            }
            this._currentHighlightedPk = primaryKey;
            this._setHighlightState(primaryKey, true);
        } else {
            this._setHighlightState(primaryKey, false);
            if (this._currentHighlightedPk === primaryKey) {
                this._currentHighlightedPk = null;
            }
        }
    }

    /**
     * Sets highlight state and updates overlay layers
     * @param primaryKey {string|number} - Primary key
     * @param on {boolean} - Enable/disable
     * @private
     */
    _setHighlightState(primaryKey, on) {
        const pkToUse = this._normalizeFeatureId(primaryKey);
        const updatedSources = new Set();
        const layersBySource = Object.values(this._current_objects).flat();
        for (const layerId of layersBySource) {
            const layer = this._map.getLayer(layerId);
            if (!layer) continue;

            const sourceId = layer.source;
            if (updatedSources.has(sourceId)) continue;
            updatedSources.add(sourceId);

            if (this._isMVT) {
                if (pkToUse == null) continue;
                try {
                    this._map.setFeatureState(
                        { source: sourceId, sourceLayer: this._mvtSourceLayer, id: pkToUse },
                        { hover: on }
                    );
                } catch (e) {}
            } else {
                const source = this._map.getSource(sourceId);
                if (!source || !source._data) continue;

                const features = source._data.features || (source._data.geojson && source._data.geojson.features) || [];
                for (const feature of features) {
                    if (feature.id == null) continue;
                    const isMatch = String(feature.id) === String(primaryKey);
                    if (isMatch) {
                        try {
                            this._map.setFeatureState(
                                { source: sourceId, id: feature.id },
                                { hover: on }
                            );
                        } catch (e) {}
                    }
                }
            }
        }

        // Update highlight overlay layers
        const highlightLayers = this._highlightLayers || [];
        for (const hl of highlightLayers) {
            if (!this._map.getLayer(hl.layerId)) continue;

            if (on && primaryKey != null) {
                const idFilter = this._buildIdFilter(primaryKey);
                const combinedFilter = this._buildFilter(['all', hl.baseGeomFilter, idFilter]);
                this._map.setFilter(hl.layerId, combinedFilter);
                try {
                    this._map.moveLayer(hl.layerId);
                } catch (e) {}
            } else {
                const emptyFilter = this._buildFilter(['all', hl.baseGeomFilter, ['==', ['id'], -1]]);
                this._map.setFilter(hl.layerId, emptyFilter);
            }
        }

        if (on) {
            // Keep measurement layers on top
            ['measure-points', 'measure-lines', 'measure-live-line', 'measure-completed-lines'].forEach(layer => {
                if (this._map.getLayer(layer)) {
                    try {
                        this._map.moveLayer(layer);
                    } catch (e) {}
                }
            });

            // Keep Geoman layers on top
            if (this._map.getStyle()) {
                const styleLayers = this._map.getStyle().layers || [];
                styleLayers.forEach(layer => {
                    if (layer.id.startsWith('gm-') || layer.id.startsWith('geoman-')) {
                        try {
                            this._map.moveLayer(layer.id);
                        } catch (e) {}
                    }
                });
            }
        }
    }

    /**
     * Builds a filter expression matching a specific native feature ID
     * @param primaryKey {string|number}
     * @returns {Array}
     * @private
     */
    _buildIdFilter(primaryKey) {
        const normalizedId = this._normalizeFeatureId(primaryKey);
        if (normalizedId == null) {
            return ['==', ['id'], -1];
        }
        if (this._isMVT) {
            return ['==', ['id'], normalizedId];
        }
        const idStr = String(primaryKey);
        if (typeof normalizedId === 'number') {
            return ['any', ['==', ['id'], normalizedId], ['==', ['to-string', ['id']], idStr]];
        }
        return ['==', ['to-string', ['id']], idStr];
    }

    /**
     * Select an object
     * @param primaryKey {string|number} - Primary key
     * @param on {boolean} - Enable/disable
     */
    select(primaryKey, on = true) {
        if (this.options.readonly) {
            return;
        }

        const pkToUse = this._normalizeFeatureId(primaryKey);
        if (pkToUse == null) {
            return;
        }

        const updatedSources = new Set();
        const layersBySource = Object.values(this._current_objects).flat();
        for (const layerId of layersBySource) {
            const layer = this._map.getLayer(layerId);
            if (!layer) continue;

            const sourceId = layer.source;
            if (updatedSources.has(sourceId)) continue;
            updatedSources.add(sourceId);

            const source = this._map.getSource(sourceId);

            if (source && source.type === 'vector' && this._mvtSourceLayer) {
                const featureState = { source: sourceId, sourceLayer: this._mvtSourceLayer, id: pkToUse };
                this._map.setFeatureState(featureState, { selected: on });
            } else if (source && source.type === 'geojson') {
                if (!source._data) continue;

                const features = source._data.features || (source._data.geojson && source._data.geojson.features) || [];
                for (const feature of features) {
                    if (feature.id == null) continue;
                    const isMatch = String(feature.id) === String(primaryKey);
                    if (isMatch) {
                        this._map.setFeatureState(
                            { source: sourceId, id: feature.id },
                            { selected: on }
                        );
                    }
                }
            }
        }
    }

    /**
     * Resets any active PK filter on MVT layers back to their base geometric filters (plus exclusions).
     */
    resetPkFilter() {
        if (!this._isMVT || !this._hasPkFilter) {
            return;
        }
        const layersBySource = Object.values(this._current_objects).flat();
        for (const layerId of layersBySource) {
            if (!this._map.getLayer(layerId)) continue;
            const baseGeomFilter = this._mvtBaseFilters && this._mvtBaseFilters[layerId];
            this._map.setFilter(layerId, this._buildFilter(baseGeomFilter || null));
        }
        this._hasPkFilter = false;
    }

    /**
     * Updates displayed objects
     * @param primaryKeys {Array<string|number>|null} - Primary keys to display, or null to clear filter in MVT mode
     */
    updateFromPks(primaryKeys) {
        if (this._currentHighlightedPk != null && primaryKeys != null) {
            const strPks = primaryKeys.map(String);
            if (!strPks.includes(String(this._currentHighlightedPk))) {
                this.highlight(this._currentHighlightedPk, false);
            }
        }

        // MVT Mode: use native feature ID filters on layers
        if (this._isMVT) {
            if (primaryKeys == null) {
                this.resetPkFilter();
                return;
            }
            const layersBySource = Object.values(this._current_objects).flat();
            const normalizedPks = [...new Set(
                primaryKeys
                    .map(pk => this._normalizeFeatureId(pk))
                    .filter(pk => pk != null)
            )];
            let pkFilter;
            if (normalizedPks.length === 0) {
                pkFilter = ['==', ['id'], -1];
            } else if (normalizedPks.every(pk => Number.isInteger(pk))) {
                // O(1) hash-table lookup in MapLibre instead of O(N) Array.indexOf with 'in'
                pkFilter = ['match', ['id'], normalizedPks, true, false];
            } else {
                const pkStrings = [...new Set(normalizedPks.map(pk => String(pk)))];
                pkFilter = ['match', ['to-string', ['id']], pkStrings, true, false];
            }

            for (const layerId of layersBySource) {
                if (!this._map.getLayer(layerId)) continue;
                // Retrieve the base geometric filter (stored during creation)
                const baseGeomFilter = this._mvtBaseFilters && this._mvtBaseFilters[layerId];
                const newFilter = baseGeomFilter
                    ? ['all', baseGeomFilter, pkFilter]
                    : pkFilter;
                this._map.setFilter(layerId, this._buildFilter(newFilter));
            }
            this._hasPkFilter = true;
            return;
        }

        if (!this._track_objects) {
            this._track_objects = {};
        }

        let sourceId = null;
        let fullFeatureCollection = null;
        const layersBySource = Object.values(this._current_objects).flat();

        if (layersBySource.length === 0) {
            console.error("No layer found in _current_objects");
            return;
        }

        // Trouver la source
        for (const layerId of layersBySource) {
            const layer = this._map.getLayer(layerId);
            if (!layer) continue;

            const currentSourceId = layer.source;
            const source = this._map.getSource(currentSourceId);
            if (source && source._data) {
                const fc = source._data.features ? source._data : (source._data.geojson || null);
                if (fc && fc.features) {
                    sourceId = currentSourceId;
                    fullFeatureCollection = fc;
                    break;
                }
            }
        }

        if (!sourceId || !fullFeatureCollection) {
            console.warn('No valid source found');
            return;
        }

        const source = this._map.getSource(sourceId);

        // Save features
        fullFeatureCollection.features.forEach(feature => {
            const featureId = feature.id ?? feature.properties?.id;
            if (featureId != null && !this._track_objects[featureId]) {
                this._track_objects[featureId] = { ...feature };
            }
        });

        // Filter features to display
        const featuresToShow = primaryKeys
            .map(pk => this._track_objects[pk])
            .filter(feature => feature);

        // Update source
        source.setData({
            type: 'FeatureCollection',
            features: featuresToShow
        });
    }

    /**
     * Move the view to an object
     * @param pk {string|number} - Primary key
     */
    jumpTo(pk) {
        let feature = null;
        const pkToUse = this._normalizeFeatureId(pk);
        const layersBySource = Object.values(this._current_objects).flat();

        if (this._isMVT) {
            // In MVT mode, use querySourceFeatures to find the feature by native MVT ID
            const queriedSources = new Set();
            for (const layerId of layersBySource) {
                const layer = this._map.getLayer(layerId);
                if (!layer || queriedSources.has(layer.source)) continue;
                queriedSources.add(layer.source);

                const features = this._map.querySourceFeatures(layer.source, {
                    sourceLayer: this._mvtSourceLayer,
                    filter: ['==', ['id'], pkToUse]
                });
                if (features.length > 0) {
                    feature = features[0];
                    break;
                }
            }
        } else {
            for (const layerId of layersBySource) {
                const layer = this._map.getLayer(layerId);
                if (!layer) continue;

                const source = this._map.getSource(layer.source);
                if (source && source._data && source._data.geojson.features) {
                    const foundFeature = source._data.geojson.features.find(
                        f => String(f.id ?? f.properties?.id) === String(pk)
                    );
                    if (foundFeature) {
                        feature = foundFeature;
                        break;
                    }
                }
            }
        }

        if (!feature) {
            console.warn(`Feature with id ${pk} not found`);
            return;
        }

        const bounds = calculateBounds(feature);
        if (bounds) {
            this._map.fitBounds(bounds, { padding: 20, maxZoom: 16, animate: false });
        }
    }

    /**
     * Retrieves an object by its key
     * @param primaryKey {string|number} - Primary key
     * @returns {Object}
     */
    getLayer(primaryKey) {
        return this._objects[primaryKey];
    }

    /**
     * Get the boundaries layer
     * @returns {*}
     */
    getBoundsLayer() {
        return this.boundsLayer;
    }

    /**
     * Fetch data to display in object popup
     * @returns {Promise<String>}
     */
    async getPopupContent(modelname, id){
        const popup_url = window.SETTINGS.urls.popup.replace(new RegExp('modelname', 'g'), modelname)
                                          .replace('0', id);

        // fetch data
        var response = await window.fetch(popup_url);
        if (!response.ok){
            throw new Error(`HTTP error! Status: ${response.status}`);
        } else {
            // parse data
            try {
                const data = await response.json();
                return data;
            } catch (error) {
                throw new Error('Cannot parse data');
            }
        }
    }
}

window.MaplibreObjectsLayer = MaplibreObjectsLayer;
