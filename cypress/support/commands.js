// ***********************************************
// This example commands.js shows you how to
// create various custom commands and overwrite
// existing commands.
//
// For more comprehensive examples of custom
// commands please read more here:
// https://on.cypress.io/custom-commands
// ***********************************************

// Login command for authenticated tests (cached across specs to avoid 25x UI logins)
Cypress.Commands.add('login', (username = 'admin', password = 'admin') => {
  cy.session(
    [username, password],
    () => {
      cy.mockTiles();
      cy.visit('/login/');
      cy.get('input[name="username"]').type(username);
      cy.get('input[name="password"]').type(password);
      cy.get('form').submit();
      cy.url().should('not.include', '/login/');
    },
    {
      cacheAcrossSpecs: true,
    },
  );
});

Cypress.Commands.add('mockTiles', () => {
  cy.intercept('https://*.openstreetmap.org/*/*/*.png', { fixture: 'images/tile_osm.png' }).as('tiles_osm');
  cy.intercept('https://*.tile.opentopomap.org/*/*/*.png', { fixture: 'images/tile_otm.png' }).as('tiles_otm');
  cy.intercept(/data\.geopf\.fr\/wmts\?LAYER=CADASTRALPARCELS/, { fixture: 'images/tile_overlay.png' }).as('tiles_overlay');
});

// Command to wait for map container to be visible
Cypress.Commands.add('waitForMap', (timeout = 15000) => {
  cy.get('.maplibre-map, #mainmap, .map-panel', { timeout }).should('be.visible');
});

// Command to wait for MapLibre style and sources to finish loading
Cypress.Commands.add('waitForMapReady', (options = {}) => {
  const timeout = options.timeout || 15000;
  cy.window({ timeout }).should((win) => {
    const mapInstance = win.MapEntity?.currentMap?.map?.getMap?.();
    expect(mapInstance, 'MapEntity.currentMap.map.getMap()').to.exist;
    expect(mapInstance.isStyleLoaded(), 'map.isStyleLoaded()').to.be.true;
  });
});

// Command to open user dropdown menu
Cypress.Commands.add('openUserMenu', () => {
  cy.get('#navbarDropdownUsermenuLink').first().click();
});

// Command to open the layer switcher menu
Cypress.Commands.add('openLayerSwitcher', () => {
  cy.get('.layer-switcher-btn, .layer-switcher-toggle, .maplibregl-ctrl-layers button').first().click({ force: true });
  cy.get('.layer-switcher-menu').should('be.visible');
});

Cypress.Commands.add('setTinyMceContent', (tinyMceId, content) => {
  cy.window().then((win) => {
    const editor = win.tinymce.get(tinyMceId);
    if (editor) {
      editor.setContent(content);
    }
  });
});

// Command to assert Geoman features count with retry capability
Cypress.Commands.add('assertGeomanFeaturesCount', (expectedCount, options = {}) => {
  const timeout = options.timeout || 10000;
  cy.window({ timeout }).should((win) => {
    expect(win.gm, 'window.gm').to.exist;
    expect(win.gm.features, 'gm.features').to.exist;

    const featureCount = win.gm.features.exportGeoJsonFromSource('gm_main').features.length;
    expect(featureCount).to.equal(expectedCount);
  });
});

// Command to assert geometry field value with retry capability
Cypress.Commands.add('assertGeomFieldValue', (assertions, options = {}) => {
  const timeout = options.timeout || 10000;
  cy.get('#id_geom', { timeout }).should(($el) => {
    const val = $el.val();
    expect(val, 'id_geom value').to.not.be.empty;

    const data = JSON.parse(val);
    assertions(data, val);
  });
});

// Command to wait for Geoman to be fully initialized
Cypress.Commands.add('waitForGeoman', (options = {}) => {
  const timeout = options.timeout || 10000;
  cy.window({ timeout }).should((win) => {
    expect(win.gm, 'window.gm').to.exist;
    expect(win.gm.features, 'gm.features').to.exist;
  });
});

// Command to wait until Geoman draw mode is deactivated
Cypress.Commands.add('waitForDrawDisabled', (mode, options = {}) => {
  const timeout = options.timeout || 5000;
  cy.window({ timeout }).should((win) => {
    expect(win.gm, 'window.gm').to.exist;
    expect(typeof win.gm.getActiveDrawModes, 'gm.getActiveDrawModes').to.equal('function');
    const activeModes = win.gm.getActiveDrawModes();
    if (mode) {
      expect(activeModes, `active draw modes should not include ${mode}`).to.not.include(mode);
    } else {
      expect(activeModes, 'active draw modes').to.be.empty;
    }
  });
  // MaplibreGeometryField schedules a follow-up `setTimeout(() => gm.disableDraw(), 50)` on gm:create;
  // wait past that 50ms window so a subsequent enableDraw() is not cancelled by it.
  // eslint-disable-next-line cypress/no-unnecessary-waiting
  cy.wait(100);
});
