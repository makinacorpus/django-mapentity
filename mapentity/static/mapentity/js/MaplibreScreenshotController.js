class MaplibreScreenshotController {
    /**
     * Control to take a screenshot of the MapLibre map.
     * @param url {string} - The server URL to send the screenshot to.
     * @param getcontext {function} - Function to get the full context of the map to capture.
     */
    constructor(url, getcontext) {
        this.url = url;
        this.getcontext = getcontext;
        this.map = null;
        this.container = null;
        this.button = null;
        this.img = null;
        this.spinner = null;
        this.isCapturing = false;
    }

    /**
     * Toggle the loading state on the screenshot control button.
     * @param loading {boolean}
     */
    setLoading(loading) {
        this.isCapturing = loading;
        if (!this.button) {
            return;
        }
        this.button.disabled = loading;
        this.button.setAttribute('aria-busy', loading ? 'true' : 'false');
        this.button.setAttribute(
            'title',
            loading ? gettext('Capturing screenshot...') : gettext('Screenshot')
        );
        this.button.classList.toggle('is-capturing', loading);
        if (this.img) {
            this.img.style.display = loading ? 'none' : '';
        }
        if (this.spinner) {
            this.spinner.style.display = loading ? 'inline-block' : 'none';
        }
    }

    /**
     * Display a dismissible Bootstrap error alert in #alert-box.
     * @param message {string} - Error message to display.
     */
    showError(message) {
        let alertBox = document.querySelector('#alert-box');
        if (!alertBox) {
            alertBox = document.createElement('div');
            alertBox.id = 'alert-box';
            alertBox.setAttribute('aria-live', 'polite');
            alertBox.setAttribute('aria-atomic', 'true');
            const layoutWrapper = document.querySelector('#layout-wrapper');
            if (layoutWrapper && layoutWrapper.parentNode) {
                layoutWrapper.parentNode.insertBefore(alertBox, layoutWrapper);
            } else {
                document.body.prepend(alertBox);
            }
        }

        const alertEl = document.createElement('div');
        alertEl.className = 'alert alert-danger alert-dismissible fade show d-flex align-items-center';
        alertEl.setAttribute('role', 'alert');

        const icon = document.createElement('i');
        icon.className = 'alert-icon bi bi-exclamation-triangle-fill mr-2';

        const textSpan = document.createElement('span');
        textSpan.className = 'alert-message flex-grow-1';
        textSpan.textContent = message;

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'close';
        closeBtn.setAttribute('data-dismiss', 'alert');
        closeBtn.setAttribute('aria-label', gettext('Close'));
        closeBtn.innerHTML = '<span aria-hidden="true">&times;</span>';

        alertEl.appendChild(icon);
        alertEl.appendChild(textSpan);
        alertEl.appendChild(closeBtn);
        alertBox.appendChild(alertEl);
    }

    /**
     * Take a screenshot of the map and send the context to the server.
     */
    async screenshot() {
        if (this.isCapturing) {
            return;
        }

        // Screenshot visual effect with jQuery
        $('<div id="overlay" style="z-index: 5000; position:fixed; top:0; left:0; width:100%; height:100%; background-color: white;"> </div>')
            .appendTo(document.body)
            .fadeOut();

        this.setLoading(true);
        const fullContext = this.getcontext();
        const formData = new FormData();
        formData.append('printcontext', fullContext);

        try {
            const response = await fetch(this.url, {
                method: 'POST',
                body: formData,
                credentials: 'same-origin',
            });

            if (!response.ok) {
                const errorText = (await response.text()).trim();
                this.showError(errorText || gettext('Screenshot failed.'));
                return;
            }

            const blob = await response.blob();
            let filename = 'screenshot.png';
            const disposition = response.headers.get('Content-Disposition') || '';
            const match = disposition.match(/filename="?([^";]+)"?/i);
            if (match && match[1]) {
                filename = match[1];
            }

            const blobUrl = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = blobUrl;
            link.download = filename;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(blobUrl);
        } catch (err) {
            this.showError(gettext('Screenshot failed: unable to reach the server.'));
        } finally {
            this.setLoading(false);
        }
    }

    /**
     * Adds the screenshot control to the MapLibre map.
     * @param map {maplibregl.Map} - The MapLibre map instance to which the control is added.
     * @returns {null} - Returns the main container of the screenshot control.
     */
    onAdd(map) {
        this.map = map; // attention: reference to the map and not an instance of MaplibreMap which itself has a reference to the map

        // Create the main container
        this.container = document.createElement('div');
        this.container.className = 'maplibregl-ctrl maplibregl-ctrl-group maplibregl-screenshot';

        // Button to take a screenshot
        const button = document.createElement('button');
        button.setAttribute('type', 'button');
        button.setAttribute('title', gettext('Screenshot'));
        button.setAttribute('aria-busy', 'false');
        button.className = 'maplibregl-ctrl-icon maplibregl-screenshot';

        const img = document.createElement('img');
        img.src = '/static/mapentity/images/screenshot.png';
        img.alt = 'Screenshot';
        img.style.width = '25px';
        img.style.height = '25px';
        img.style.padding = '2px';

        const spinner = document.createElement('span');
        spinner.className = 'spinner-border spinner-border-sm text-secondary';
        spinner.setAttribute('role', 'status');
        spinner.setAttribute('aria-hidden', 'true');
        spinner.style.display = 'none';

        button.appendChild(img);
        button.appendChild(spinner);
        this.container.appendChild(button);

        this.button = button;
        this.img = img;
        this.spinner = spinner;

        // Add the click event to take a screenshot
        button.onclick = () => this.screenshot();

        return this.container;
    }
}

window.MaplibreScreenshotController = MaplibreScreenshotController;
