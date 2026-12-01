class MaplibreMapentityTogglableFilter {
    constructor() {
        this.button = document.getElementById('filters-btn');
        this.fields = {};
        this.visible = false;
        this.loaded_form = false;

        if (!this.button) {
            console.error('Required button element not found');
            return;
        }

        this.button.setAttribute('type', 'button');

        this.initModal();
        this.initHoverPopover();
        this.initEventListeners();
    }

    initModal() {
        if (typeof $ === 'undefined') {
            console.error('jQuery not available for modal');
            return;
        }

        const modalEl = document.getElementById('filters-modal');
        if (!modalEl) {
            console.error('Filters modal element not found');
            return;
        }

        // Move modal to document.body to avoid stacking context issues
        if (modalEl.parentElement !== document.body) {
            document.body.appendChild(modalEl);
        }

        this.modal = $(modalEl);
        this.modal.modal({
            show: false,
            focus: false,
        });

        this.modal.on('show.bs.modal', () => {
            this.visible = true;
            this.hideinfo();
        });

        this.modal.on('hide.bs.modal hidden.bs.modal', () => {
            this.visible = false;
        });
    }

    initHoverPopover() {
        if (typeof $ === 'undefined' || !this.button) {
            return;
        }

        this.hover = $(this.button).popover({
            placement: 'bottom',
            fallbackPlacement: ['bottom', 'top', 'left', 'right'],
            trigger: 'manual',
            container: 'body',
            boundary: 'viewport',
            html: true,
            template: '<div class="popover filters-summary-popover" role="tooltip"><div class="arrow"></div><h3 class="popover-header"></h3><div class="popover-body"></div></div>',
            content: () => this.infos(),
            title: () => tr("Current criteria"),
        });
    }

    /**
     * Initialize event listeners for buttons and fields
     */
    initEventListeners() {
        this.button.addEventListener('mouseenter', () => this.showinfo());
        this.button.addEventListener('mouseleave', () => this.hideinfo());

        this.button.addEventListener('click', (e) => {
            e.stopPropagation();
            this.toggle();
        });

        const filterBtn = document.getElementById('filter');
        if (filterBtn) {
            filterBtn.addEventListener('click', () => this.hide());
        }

        this.attachFieldEvents();
    }

    /**
     * Attach events to filter form fields
     */
    attachFieldEvents() {
        if (typeof $ !== 'undefined') {
            $('#mainfilter').find('select, input').on('change', (e) => {
                this.setfield(e.currentTarget);
            });
        } else {
            document.querySelectorAll('#mainfilter select, #mainfilter input').forEach(element => {
                element.addEventListener('change', () => this.setfield(element));
            });
        }
    }

    /**
     * Loads the filter form from the URL specified in the filter-url attribute
     * @param mapsync {MaplibreMapListSync} - Instance of MaplibreMapListSync for filter synchronization
     * @param callback {Function} - Function to execute when filters are loaded
     * @returns {Promise<void>} - Returns a promise that resolves when the form is loaded
     */
    async load_filter_form(mapsync, callback) {
        const mainfilter = document.getElementById('mainfilter');
        if (!mainfilter || this.loaded_form) {
            return;
        }

        const filterUrl = mainfilter.getAttribute('filter-url');
        if (!filterUrl) {
            console.error('Filter URL not found');
            return;
        }

        const sync = mapsync || window.MapEntity?.mapsync;

        // Save current values from mainfilter before replacing it
        const currentFormData = new FormData(mainfilter);
        const currentValues = {};
        for (const [key, value] of currentFormData.entries()) {
            if (value !== '') {
                if (currentValues[key] !== undefined) {
                    if (!Array.isArray(currentValues[key])) {
                        currentValues[key] = [currentValues[key]];
                    }
                    currentValues[key].push(value);
                } else {
                    currentValues[key] = value;
                }
            }
        }

        try {
            const response = await fetch(filterUrl);
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const responseText = await response.text();

            const spinner = document.querySelector('#filters-panel .filter-spinner-container');
            if (spinner) {
                spinner.style.display = 'none';
            }

            mainfilter.outerHTML = responseText;
            const newMainFilter = document.getElementById('mainfilter');

            if (!newMainFilter) {
                throw new Error('New main filter not found after replacement');
            }

            newMainFilter.classList.add('filter-form-loaded');

            // Update mapsync elements and bounds on the new form
            if (sync) {
                sync.updateFilterElements(newMainFilter);
            }

            // Restore previous values into newMainFilter
            for (const [key, val] of Object.entries(currentValues)) {
                if (key === 'bbox') {
                    const bboxInput = newMainFilter.querySelector('#id_bbox');
                    if (bboxInput && !bboxInput.value) {
                        bboxInput.value = val;
                    }
                    continue;
                }
                const input = newMainFilter.querySelector(`[name="${key}"]`);
                if (!input) continue;
                if (input.type === 'checkbox' || input.type === 'radio') {
                    input.checked = val === 'true' || val === 'on' || val === true;
                } else if (input.tagName === 'SELECT') {
                    const values = Array.isArray(val) ? val : [val];
                    Array.from(input.options).forEach(opt => {
                        opt.selected = values.includes(opt.value);
                    });
                } else {
                    input.value = val;
                }
            }

            // Attach events to buttons and fields
            this._attachFormEvents(sync, newMainFilter);

            // Managing Multiple Selects
            this._setupSelects(newMainFilter);

            // Rearrange the right filters
            this._reorganizeRightFilters(newMainFilter);

            // Dispatch custom event
            this._dispatchFilterEvent();

            this.loaded_form = true;

            if (callback) {
                await callback.apply();
            }

            // Force Select2 initialization on non-autocomplete fields
            $('#mainfilter select:not([data-autocomplete-light-function])').select2({
                allowClear: true,
                theme: 'bootstrap4',
            });

            // Initialize DAL autocomplete fields if present
            if (window.__dal__initialize) {
                $('#mainfilter [data-autocomplete-light-function]').each(function() {
                    window.__dal__initialize(this);
                });
            }

            // Re-populate this.fields for criteria info and badge
            newMainFilter.querySelectorAll('select, input').forEach(element => {
                this.setfield(element);
            });

        } catch (error) {
            console.error('Error loading filter form:', error);
            this.showError('Error loading filter form');
        }
    }

    /**
     * Attach events to filter form buttons and fields
     * @param mapsync {MaplibreMapListSync} - Instance of MaplibreMapListSync for filter synchronization
     * @param newMainFilter {HTMLElement} - The new main filter element
     * @private
     */
    _attachFormEvents(mapsync, newMainFilter) {
        const filterBtn = newMainFilter.querySelector('#filter');
        const resetBtn = newMainFilter.querySelector('#reset');

        if (filterBtn && mapsync?._onFormSubmit) {
            filterBtn.addEventListener('click', (e) => {
                mapsync._onFormSubmit(e);
                this.hide();
            });
        }

        if (resetBtn && mapsync?._onFormReset) {
            resetBtn.addEventListener('click', (e) => mapsync._onFormReset(e));
        }

        if (typeof $ !== 'undefined') {
            $(newMainFilter).find('select, input').on('change', (e) => {
                this.setfield(e.currentTarget);
            });
        } else {
            newMainFilter.querySelectorAll('select, input').forEach(element => {
                element.addEventListener('change', () => this.setfield(element));
            });
        }
    }

    /**
     * Configure multiple selects
     * @param newMainFilter {HTMLElement} - The new main filter element
     * @private
     */
    _setupSelects(newMainFilter) {
        const multipleSelects = newMainFilter.querySelectorAll('select[multiple]');

        multipleSelects.forEach(select => {
            // Event listener for the filter-set class
            select.addEventListener('change', (e) => {
                const name = e.target.getAttribute('name');
                const container = document.querySelector(`div#id_${name}_chzn > ul`);
                const hasSelectedOption = Array.from(e.target.options).some(option => option.selected);

                if (container) {
                    container.classList.toggle('filter-set', hasSelectedOption);
                }
            });
        });
    }

    /**
     * Reorganizes the right filters in the main container
     * @param newMainFilter {HTMLElement} - The new main filter element
     * @private
     */
    _reorganizeRightFilters(newMainFilter) {
        const rightContainer = document.querySelector('#mainfilter > .right');
        if (!rightContainer) {
            return;
        }

        newMainFilter.querySelectorAll('.right-filter').forEach(filter => {
            const p = filter.closest('p');
            if (p) {
                rightContainer.appendChild(p);
            }
        });
    }

    /**
     * Triggers a custom event for filters
     * @private
     */
    _dispatchFilterEvent() {
        const context = document.body.dataset;
        if (context?.modelname) {
            window.dispatchEvent(new CustomEvent('entity:view:filter', {
                detail: { modelname: context.modelname }
            }));
        }
    }

    /**
     * Display an error message in the console
     * @param message
     */
    showError(message) {
        console.error(message);
    }

    /**
     * Display the information popover (hover) if the modal is not visible
     */
    showinfo() {
        if (this.visible) {
            return;
        }

        if (!this.hover) {
            return;
        }

        try {
            this.hover.popover('show');
        } catch (error) {
            console.error('Error showing info popover:', error);
        }
    }

    /**
     * Hide the information popover (hover) if it is visible
     */
    hideinfo() {
        if (this.hover) {
            try {
                this.hover.popover('hide');
            } catch (error) {
                console.error('Error hiding info popover:', error);
            }
        }
    }

    /**
     * Display active filter information
     * @returns {string}
     */
    infos() {
        const entries = Object.values(this.fields);
        if (entries.length === 0) {
            return `<p class="mb-0 text-muted">${this._escapeHtml(tr("No filter"))}</p>`;
        }

        const items = entries.map(f => {
            const safeValue = this._escapeHtml(f.value);
            const safeLabel = this._escapeHtml(f.label);
            return `<li><span class="filter-info">${safeLabel}</span> : ${safeValue}</li>`;
        }).join('');

        return `<ul class="list-unstyled mb-0">${items}</ul>`;
    }

    /**
     * Escape HTML special characters in a string
     * @param str {string|null|undefined} - The string to escape
     * @returns {string} - The escaped string
     * @private
     */
    _escapeHtml(str) {
        if (str === null || str === undefined) return '';

        return String(str).replace(/[&<>"']/g, (char) => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#x27;'
        }[char]));
    }

    /**
     * Show the filter modal
     */
    show() {
        if (!this.modal) {
            console.warn('Filters modal not initialized');
            return;
        }
        this.hideinfo();
        this.modal.modal('show');
    }

    /**
     * Hide the filter modal
     */
    hide() {
        if (!this.modal) {
            return;
        }
        this.modal.modal('hide');
    }

    /**
     * Toggle the filter modal display
     */
    toggle() {
        if (!this.modal) {
            console.warn('Filters modal not initialized');
            return;
        }

        if (this.visible) {
            this.hide();
        } else {
            this.show();
        }
    }

    /**
     * Updates the state of a filter field
     * @param field {HTMLElement} - The field element to update
     * @returns {boolean} - Returns true if the field is set, false otherwise
     */
    setfield(field) {
        if (!field || !field.name) return false;

        const $field = $(field);
        const name = field.name;
        const label = $field.data('label') || name;
        let val = $field.val();
        let set = val !== '' && val !== null && !Array.isArray(val) || (Array.isArray(val) && val.length > 0 && val[0] !== '');

        // Logic for different field types
        if ($field.is('input[type=hidden]')) {
            set = false;
        } else if ($field.is('input[type=checkbox], input[type=radio]')) {
            set = field.checked;
        } else if ($field.is('select[multiple]')) {
            set = val !== null && val.length > 0 && !(val.length === 1 && val[0] === '');
        } else if ($field.is('select')) {
            set = val !== '' && val !== null;
        }

        // Determine the display value
        let value = val;
        if (field.tagName === 'SELECT') {
            value = $field.find('option:selected').toArray()
                .map(option => $(option).text())
                .join(', ');
        }

        // Update fields and classes
        if (set) {
            this.fields[name] = { name, val, value, label };
            $field.addClass('filter-set');
        } else {
            delete this.fields[name];
            $field.removeClass('filter-set');
        }

        this.setsubmit();
        return set;
    }

    /**
     * Updates the submit button state based on active filters
     */
    setsubmit() {
        const btn = document.getElementById('filters-btn');
        if (!btn) return;

        const hasFilters = Object.keys(this.fields).length > 0;

        if (hasFilters) {
            btn.classList.remove('btn-info');
            btn.classList.add('btn-warning');
        } else {
            btn.classList.add('btn-info');
            btn.classList.remove('btn-warning');
        }
    }
}

window.MaplibreMapentityTogglableFilter = MaplibreMapentityTogglableFilter;
