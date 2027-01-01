/**
 * OpenAVC Panel UI — Phase 1
 *
 * Connects to the backend via WebSocket, renders the touch panel UI
 * from JSON definitions, and sends user interactions back to the server.
 */

import { NOT_APPROVED_CLOSE, PanelAccess, inRemoteSession } from './modules/access.js';
import { PERSON_HERE, PERSON_HERE_TO_BUILDER, watchForPerson } from './modules/person_here.js';
import { assetUrl, basePath } from './modules/base_path.js';
import { ASK_AGAIN_SOON, NOT_READY_CLOSE, SHOW_SERVER_PAGE, STARTING_RETRY_MS } from './modules/not_ready.js';
import { afterClose, sayDropped, sayServed, secureAddress } from './modules/moved.js';
import { afterCertificate } from './modules/certificate.js';
import { PanelCode } from './modules/panel_code.js';
import { lookNamesWords, lookPictures, mapColor, pickLook, withTwoStateWords } from './modules/looks.js';
import { applyStyle, clearStateColours, dropFadedBackground, fadedLayerOf } from './modules/paint.js';
import { clearMatrixOverlays, createMatrix } from './modules/matrix.js';
import { ColorPicker } from './modules/color_picker.js';
import { FaderControl, SliderControl } from './modules/level.js';
import { boundedNumber, chosenWord, panelSetting } from './modules/project_values.js';
import {
    FrameStatusWatch, drawFrame, fetchExtToken, framePlaceholder, loadPanelElementExtensions,
    pluginNamespace, pushToFrames, retellTheme,
} from './modules/frames.js';
import { WebFrameWatch, drawWebPage, keepsFrame, showCurrentAddress } from './modules/web.js';
import { ListControl, rowsFromState, showListSelection } from './modules/list.js';
import { GaugeControl } from './modules/gauge.js';
import { LevelMeterControl } from './modules/meter.js';
import { nothingToShow } from './modules/readings.js';
import { ClockControl, ClockTicker } from './modules/clock.js';
import { KeypadControl } from './modules/keypad.js';
import { TextEditor } from './modules/text_edit.js';
import { PanelLock } from './modules/lock.js';
import { SoundPlayer } from './modules/sound.js';
import { PanelTheme, ThemeStudioPicker } from './modules/theme.js';
import { UiOverrides } from './modules/overrides.js';
import { chosen, markControl, markRefused } from './modules/automatic.js';
import { PanelStatus } from './modules/panel_status.js';
import { Tryout, isTryout } from './modules/tryout.js';
import { Availability, changeReaches, devicesFlipped } from './modules/availability.js';
import { FailureBand, pressedCopy, watchLandings } from './modules/failure_band.js';
import { MacroRuns } from './modules/macro_runs.js';
import { ProjectStylesheet } from './modules/stylesheet.js';
import { attachPress, pressOf } from './modules/press.js';
import {
    drawFace, lookWords, ownWords, presetWords, redrawPicture, repaint, showsWords,
} from './modules/button.js';
import { toggleLit, toggleNamesWords, toggleWords } from './modules/toggle.js';
import { litStyle } from './modules/lit.js';
import {
    followName, followRows, hasCaption, liveNameOf, namedDefinition, takeName, takeRows,
} from './modules/live_name.js';
import { richText, valueWords, wordsWhileAway } from './modules/label.js';
import { showPicture } from './modules/image.js';
import {
    drawNavFace, markCurrent, nameNav, navFaceWords, navLook, navWords, showsItsPage,
} from './modules/nav.js';
import { drawIcon, iconNode, nameAfterWords, removeWords, showWords } from './modules/words.js';
import { drawShown, visibilityOf, visibleOverride } from './modules/visibility.js';
import {
    REM_BASE_PX, applyCoordinateSpaces, applyLivePlacements, applyVminOverride, drawElementTree, drawSnapRuler,
    masterOrientation, masterPlacement, placeElement, selectLayout, viewportOrientation,
} from './modules/layout.js';
import {
    BACK, DISMISS, closeOverlayFrame, drawOverlayFrame, drawnAgainOn, isCustomPage, isSubpage, masterDrawsOn, opensOver,
    pageBehind, pageDrawsNothing, pageOnCanvas, pageOpening, pageRunsAuthorMarkup, rememberPage, showsOpening,
} from './modules/pages.js';
import {
    carries, definitionIn, demoStateOf, isBuilderFrame, listenToBuilder, postToBuilder, startingTextSizes,
} from './modules/builder_link.js';
import {
    drawSelect, drawTextInput, renameOptions, showSelectLook, showSelectValue, showTextValue,
} from './modules/fields.js';
import { installSessionBridge } from './modules/session.js';
import { EVALUATORS, RENDERERS } from './modules/dispatch.js';
import { Surface, Surfaces, takeAway } from './modules/surface.js';
import { SubpageContainers } from './modules/subpage.js';

// The Programmer's sign-in, carried on every /api request and the socket
// when the IDE embeds this panel; installed before anything fetches.
installSessionBridge(window);

/**
 * What the panel does with each frame the server sends, by its `type`: the
 * whole state, a change, keys going away, the project, its ui/ files and its
 * saved themes, a page change, a Sub-page Container shown another sub-page,
 * a macro run's progress, and a refusal or a failed ack.
 */
const FRAMES = new Map([
    ['ping', (app) => app.send({ type: 'pong' })],
    ['state.snapshot', (app, msg) => app._takeSnapshot(msg)],
    ['state.update', (app, msg) => app._takeChanges(msg)],
    ['state.delete', (app, msg) => app._dropKeys(msg)],
    ['ui.definition', (app, msg) => app._takeDefinition(msg)],
    ['ui.files', (app, msg) => app._takeFilesVersion(msg)],
    ['themes.changed', (app, msg) => { if (!app.embedded) app.theme.takeChange(msg.theme_id); }],
    ['ui.navigate', (app, msg) => { if (msg.page_id) app.navigateToPage(msg.page_id); }],
    ['ui.subpage', (app, msg) => { if (msg.container_id && msg.page_id) app._subpages.show(msg.container_id, msg.page_id); }],
    ['macro.running', (app, msg) => app.macroRuns.alreadyRunning(msg)],
    ['macro.started', (app, msg) => app.macroRuns.started(msg)],
    ['macro.progress', (app, msg) => app.macroRuns.progress(msg)],
    ['macro.step_error', (app, msg) => app.macroRuns.stepFailed(msg)],
    ['macro.completed', (app, msg) => app.macroRuns.ended(msg)],
    ['macro.error', (app, msg) => app.macroRuns.ended(msg)],
    ['macro.cancelled', (app, msg) => app.macroRuns.ended(msg)],
    ['error', (app, msg) => app._takeRefusal(msg)],
    ['command.ack', (app, msg) => app._takeAck(msg)],
    ['state.set.ack', (app, msg) => app._takeAck(msg)],
]);

/** How the page on screen goes when no page replaces it: at once, with no transition. */
const LEAVE_AT_ONCE = { transition: 'none', duration: 0 };

/**
 * A Container's caption at its `label_position`: against the top or the
 * bottom edge, and at the left, the middle or the right.
 */
function placeGroupCaption(label, labelPos) {
    if (labelPos.startsWith('top')) {
        label.style.top = '0';
    } else {
        label.style.bottom = '0';
    }
    if (labelPos.endsWith('left')) {
        label.style.left = '0.5714rem';
    } else if (labelPos.endsWith('center')) {
        label.style.left = '50%';
        label.style.transform = 'translateX(-50%)';
    } else if (labelPos.endsWith('right')) {
        label.style.right = '0.5714rem';
    }
    return label;
}

/**
 * Forget what a binding last drew. A binding's renderer remembers its last
 * value on the binding (`_last*`) and skips a write that would change
 * nothing; a redraw that has to put the control back whatever is on screen
 * forgets it first.
 */
function forgetDrawn(b) {
    for (const k of Object.keys(b)) {
        if (k.startsWith('_last')) delete b[k];
    }
}

class PanelApp {
    constructor() {
        const params = new URLSearchParams(window.location.search);
        // Edit mode — iframe embedded in the UI Builder design canvas. No WS, no
        // binding sends, no idle/lock, no transitions. Definition arrives via
        // postMessage from the parent programmer window.
        this.editMode = params.get('edit') === '1';
        // Embedded — the Programmer's Preview or design canvas, which mark the
        // URL they open (preview=1, edit=1). The parent is authoritative for the
        // project definition; WS is used only for live device state. Any other
        // page that frames the panel (a signage player, a dashboard's card)
        // gets an ordinary panel, as a standalone tab does: the server's
        // definitions, the panel check-in, a panel connection.
        this.embedded = isBuilderFrame(params, this.editMode);
        // Embedded to be tried out: live in every way, connected to nothing.
        this.tryout = isTryout(params, this.embedded) ? new Tryout(this._tryoutHost()) : null;
        // An embedder pins the type scale by handing us the preset's vmin in px.
        applyVminOverride(params.get('vmin'));
        this.ws = null;
        this.state = {};
        this.uiDef = null;
        this.uiSettings = {};
        // Without an explicit page link, wait for the definition and use its
        // home page. A page named "main" can exist without being home.
        this.currentPage = params.get('page') || '';
        // The way round the arrangement currently being drawn is. Set per
        // render; seeded here so a renderer reached before any page is drawn
        // still has an answer rather than `undefined`.
        this._drawnOrientation = 'landscape';
        this.snapshotReceived = false;
        this.root = document.getElementById('panel-root');
        this.statusEl = document.getElementById('connection-status');
        // The page drawn last, and each overlay open over it, oldest first,
        // with everything their controls started (modules/surface.js): their
        // bindings, their element maps (element_id -> {el, elementDef}), their
        // timers and what else each ends.
        this._surfaces = new Surfaces();
        // The Sub-page Containers on screen and the sub-page each was last
        // switched to (modules/subpage.js).
        this._subpages = new SubpageContainers(this._subpageHost());
        // The page draw under way, if any, and whether another was asked for
        // while it ran (renderCurrentPage).
        this._pageDraw = null;
        // Whether what is on screen is ending only to be drawn again, and the
        // page drawn next while it ends (_clearScreen).
        this._redrawing = false;
        this._nextPageId = null;
        // Whether the draw under way is the idle return's (_returnToIdlePage).
        this._startingOver = false;
        // Whether what a control shows can be believed and whether a press on
        // it can land, and Preview's copy of what each press reaches
        // (modules/availability.js).
        this.availability = new Availability(this._availabilityHost());
        // Editing words in place on the design canvas (modules/text_edit.js):
        // the edit in flight, and the gate both of its doors ask.
        this._textEditor = new TextEditor(this._textEditHost());
        // ui.<id>.* overrides a script or macro sets (modules/overrides.js).
        this._overrides = new UiOverrides(this._overridesHost());
        this.holdTimers = {};        // element_id -> interval for hold-repeat mode
        this._holdEnds = {};         // element_id -> unregisters its hold from its surface
        document.addEventListener('visibilitychange', () => {
            if (document.hidden) this._endAllHolds();
        });
        this._pluginMessageHandlers = new Set(); // Track all plugin iframe message handlers
        this._clocks = new ClockTicker();  // Every clock on screen, one interval; meeting starts outlive a redraw
        this._pendingBindingKeys = null; // Batched binding keys for rAF
        this._bindingRafId = null;       // requestAnimationFrame ID
        this.pageHistory = [];       // Stack of previously-visited regular pages (newest on top) for $back
        this._previewPageId = null;  // Page the builder's preview last asked for (see _showPageAsRuntimeWould)
        this._navigatingBack = false; // Skip history push when navigateToPage is recursing for $back
        // The macro runs in flight and which of them this panel started
        // (modules/macro_runs.js).
        this.macroRuns = new MacroRuns(this._macroRunsHost());
        // Which panel code the server serves (modules/panel_code.js).
        this._panelCode = new PanelCode();
        this.reconnectDelay = 1000;
        this.maxReconnectDelay = 30000; // matches the backoff cap used in onclose
        this.reconnectAttempts = 0;
        // What the panel says about itself over the whole page (modules/panel_status.js).
        this._status = new PanelStatus(this._statusHost());
        this._lastTouchedElementId = null; // control the next failure is about
        this._landedOn = watchLandings(document); // and which copy of it was pressed
        // Why the last press did not work (modules/failure_band.js).
        this._failureBand = new FailureBand(this._failureBandHost());
        // The PIN lock and the idle timer (modules/lock.js).
        this.lock = new PanelLock(this._lockHost());
        this.access = new PanelAccess({
            hidePageStatus: () => this._hidePageStatus(),
            showPageStatus: () => this._showPageStatus(),
            endHolds: () => this._endAllHolds(),
        });
        // The theme every control draws from (modules/theme.js).
        this.theme = new PanelTheme(this._themeHost());
        // The project's own stylesheet (modules/stylesheet.js).
        this._stylesheet = new ProjectStylesheet();
        // Sound the audio player plugin asks for (modules/sound.js).
        this._sound = new SoundPlayer(this._soundHost());
        // Plugin panel_elements lookup: pluginId -> {[type]: extension}.
        // Populated once at startup via /api/plugins/extensions so per-element
        // iframe sandbox / allow attributes can apply the plugin's declared
        // permissions instead of always defaulting to allow-scripts only.
        this._pluginExtensions = {};
        // What each frame's own request answered, for its file check.
        this._frameStatus = new FrameStatusWatch();
        // Somebody using a page in a Web Page element is using the panel, and
        // so is somebody in a custom control or a plugin's element. A watch
        // each: the idle return loads a used Web Page afresh, never a control.
        this._webWatch = new WebFrameWatch(window, () => this._personIsHere());
        this._controlWatch = new WebFrameWatch(window, () => this._personIsHere());
    }

    /** The bindings a control being drawn registers: the surface being drawn's.
     *  Every binding on screen is `_surfaces.everyBinding()`. */
    get bindings() { return this._surfaces.drawing.bindings; }

    set bindings(list) { this._surfaces.drawing.bindings = list; }

    /** The controls of the surface being drawn, by element id.
     *  Every control on screen, each copy of one drawn twice, is
     *  `_surfaces.everyControl()`. */
    get elementMap() { return this._surfaces.drawing.elementMap; }

    set elementMap(map) { this._surfaces.drawing.elementMap = map; }

    /** The page ids of the overlays open, oldest first. */
    get overlayStack() { return this._surfaces.overlays.map((surface) => surface.pageId); }

    /** What the availability rule reads from the panel, each at call time. */
    _availabilityHost() {
        return {
            state: () => this.state,
            settings: () => this.uiSettings,
            editMode: () => this.editMode,
            controls: () => this._surfaces.everyControl(),
            controlOf: (binding) => this._surfaces.controlOf(binding),
        };
    }

    /** What the macro runs read from the panel and ask of it, each at call time. */
    _macroRunsHost() {
        return {
            controls: () => this._surfaces.everyControl(),
            controlsOf: (elementId) => this._surfaces.controlsOf(elementId),
            bindings: () => this._surfaces.everyBinding(),
            recordSource: (node, path) => this._textEditor.recordSource(node, path),
            progressOf: (macroId) => this.state[`system.macro.${macroId}.progress`],
            take: (changes) => this._takeChanges({ changes }),
            showFailure: (text) => this._failureBand.show(text),
            revert: () => this._revertRefusedInteraction(null),
        };
    }

    /** What a panel being tried out makes happen, each through the door a real one comes through. */
    _tryoutHost() {
        return {
            runs: () => this.macroRuns,
            set: (changes) => this._takeChanges({ changes }),
            refuse: (elementId) => this._revertRefusedInteraction(elementId),
            fail: (text) => this._failureBand.show(text),
            quiet: () => this._failureBand.dismiss(),
            connected: (is) => this.setConnectionStatus(is),
            word: (connected) => this._status.word(connected),
        };
    }

    /** What the panel's own status reads from it, each at call time. */
    _statusHost() {
        return {
            settings: () => this.uiSettings,
            state: (key) => this.state[key],
            hasProject: () => !!this.uiDef,
            designing: () => this.editMode,
            builderPreview: () => this.embedded && !this.tryout,
            embedded: () => this.embedded,
            root: () => this.root,
            wordEl: () => this.statusEl,
            revert: (elementId) => this._revertRefusedInteraction(elementId),
        };
    }

    /** What the failure band reads from the panel, each at call time. */
    _failureBandHost() {
        return {
            speaks: () => {
                const [touched] = this._lastTouchedElementId
                    ? this._surfaces.controlsOf(this._lastTouchedElementId)
                    : [];
                return chosen(this.uiSettings, touched?.elementDef, 'error_messages') !== false;
            },
            // Of two copies of the control on screen, the one pressed.
            touchedNode: () => {
                const copies = this._lastTouchedElementId
                    ? this._surfaces.controlsOf(this._lastTouchedElementId)
                    : [];
                return pressedCopy(copies.map((entry) => entry && entry.el).filter(Boolean), this._landedOn.node);
            },
        };
    }

    /** What the in-place text editor reads from the panel, each at call time. */
    _textEditHost() {
        return {
            editMode: () => this.editMode,
            state: () => this.state,
            ui: () => this.uiDef,
            page: () => this.currentPage,
            post: (msg) => this._postToParent(msg),
        };
    }

    /** What the lock and the idle timer read from the panel, each at call time. */
    _lockHost() {
        return {
            editMode: () => this.editMode,
            uiSettings: () => this.uiSettings,
            pages: () => this.uiDef?.pages,
            offline: () => this._status.lost,
            activity: () => this.resetIdleTimer(),
            goIdle: (pageId) => this._returnToIdlePage(pageId),
        };
    }

    /** What the ui overrides read from the panel, each at call time. */
    _overridesHost() {
        return {
            state: () => this.state,
            holds: (el) => this._textEditor.holds(el),
            setLabelText: (node, text, path) => this._setLabelText(node, text, path),
            redraw: (elementId, control) => this._redrawControl(elementId, control),
            showAddress: (el) => showCurrentAddress(el),
        };
    }

    /** What the Sub-page Containers read from the panel and ask of it, each at call time. */
    _subpageHost() {
        return {
            pages: () => this.uiDef?.pages,
            surfaces: () => this._surfaces,
            drawPage: (page, node) => this._drawSubpage(page, node),
            switched: (boxes) => this._afterSubpageSwitch(boxes),
        };
    }

    /** What the theme reads from the panel and asks of it, each at call time. */
    _themeHost() {
        return {
            draw: () => this.renderCurrentPage({ inPlace: true }),
            repaint: () => this._repaint(),
            retellFrames: () => retellTheme(this._surfaces.everyControl()),
            settings: () => this.uiDef?.settings,
            pages: () => this.uiDef?.pages,
            onScreen: () => this._pagesOnScreen(),
        };
    }

    /** Every page drawn now: the page, each overlay open over it and each sub-page a container shows. */
    _pagesOnScreen() {
        const ids = new Set([this._surfaces.page.pageId, ...this.overlayStack, ...this._subpages.shownPages()]);
        return (this.uiDef?.pages || []).filter((page) => ids.has(page.id));
    }

    /** What the sound player reads from the panel, each at call time. */
    _soundHost() {
        return {
            state: () => this.state,
            editMode: () => this.editMode,
        };
    }

    // The plugin panel elements the server lists, read once at start, so a
    // plugin frame's sandbox and allow attributes take what its plugin declared.
    async _loadPluginExtensions() {
        await loadPanelElementExtensions(() => this._pluginExtensions);
    }

    // A plugin-scoped token for a frame that declared ext_auth (modules/frames.js).
    async _fetchPluginExtToken(pluginId) {
        return fetchExtToken(pluginId);
    }

    async start() {
        // Any embedded iframe accepts project updates from the parent programmer
        // window. Preview mode embeds the iframe but still opens WS for live state;
        // edit mode embeds it and skips WS entirely.
        if (this.embedded) {
            this._setupEditModeListener();
        }
        this._watchForPerson();
        if (this.editMode) {
            this._hideLoadingState();
            if (this.statusEl) {
                this.statusEl.style.display = 'none';
                this.statusEl.remove();
                this.statusEl = null;
            }
            const offline = document.getElementById('offline-overlay');
            if (offline) offline.style.display = 'none';
            console.log('[panel-edit] start: edit mode, waiting for editor-init from parent');
            this._fetchProjectAndRender();
            this._postToParent({ type: 'openavc:editor-ready' });
            return;
        }
        if (this.tryout) {
            this._hideLoadingState();
            this._postToParent({ type: 'openavc:editor-ready' });
            return;
        }
        // Whether this device may connect is settled before anything else is
        // fetched: a device that is not approved sees the waiting screen and
        // nothing more. The Programmer's Preview is parent-driven and carries
        // the Programmer's own session on its socket, so it skips the check-in.
        if (!this.embedded) {
            await this.access.waitForAccess();
        }
        // Load plugin extensions before the first render so per-element
        // iframe sandbox / allow attributes can be applied correctly.
        // Best-effort: if the fetch fails or hangs, we proceed with defaults.
        await this._loadPluginExtensions();
        this.lock.listenForActivity();
        this._sound.allowOnFirstTouch();
        this.connect();
    }

    _fetchProjectAndRender() {
        // The RESOLVED ui, not /api/project. A matrix's sources and destinations
        // are expanded on the server (matrix plan D6) and this renderer has no
        // expander, so the authoring copy would draw an empty matrix here.
        fetch(`${basePath()}/api/ui/resolved`)
            .then(r => r.ok ? r.json() : null)
            .then(proj => {
                if (!proj || !proj.ui) {
                    console.warn('[panel-edit] no project available from /api/ui/resolved');
                    return;
                }
                // If the parent already pushed a definition, don't clobber it.
                if (this.uiDef) {
                    console.log('[panel-edit] fetched project but parent already provided one; skipping');
                    return;
                }
                console.log('[panel-edit] rendering from fetched project');
                this.uiDef = proj.ui;
                this.uiSettings = proj.ui.settings || {};
                this._status.choices();
                this.state = {};
                this.snapshotReceived = true;
                this._setupViewportListener();
                this.renderCurrentPage();
            })
            .catch(err => console.warn('[panel-edit] fetch failed:', err));
    }

    /** To the Builder, when this panel is its canvas or Preview (modules/builder_link.js). */
    _postToParent(msg) {
        postToBuilder(this.embedded, msg);
    }

    /** What the Builder tells the canvas and Preview, from the parent on this origin only. */
    _setupEditModeListener() {
        listenToBuilder({
            project: (msg) => this._takeEditorProject(msg),
            page: (msg) => this._takeEditorPage(msg),
            // A double-click on the Builder's overlay. The iframe takes no
            // pointer events in edit mode, so the element arrives by id rather
            // than by the click landing in here.
            editText: (msg) => {
                if (this.editMode && msg.elementId) this._textEditor.begin(String(msg.elementId));
            },
            cancelText: () => this._textEditor.cancel(),
            // A drag in progress. The builder commits geometry to its store
            // once, on pointer-up, so between those it just tells us where the
            // boxes are and we move the nodes we already have -- four inline
            // styles instead of rebuilding a page sixty times a second.
            placements: (msg) => {
                if (this.editMode) applyLivePlacements(msg.placements);
            },
            // What the devices report moved, drawn as a panel in a space
            // draws it. Preview has a socket of its own to hear it from.
            values: (msg) => {
                if (!this.editMode) return;
                this._takeChanges(msg);
                this._dropKeys({ keys: msg.gone });
            },
        });
    }

    /** A definition from the Builder (editor-init, editor-project), drawn as the canvas or Preview draws it. */
    _takeEditorProject(msg) {
        const ui = definitionIn(msg);
        if (!ui) return;
        this.uiDef = ui;
        this.uiSettings = ui.settings || {};
        this._takeEditorView(msg);
        this._status.choices();
        // Edit mode has no WS, nor has a panel being tried out, so the parent
        // supplies state (or none). Preview mode has a WS that manages state —
        // don't clobber it.
        if (this.editMode || this.tryout) this.state = demoStateOf(msg);
        this.snapshotReceived = true;
        this._setupViewportListener();
        if (this.editMode) {
            if (msg.pageId) this.currentPage = msg.pageId;
            this.renderCurrentPage();
        } else {
            // Preview: an overlay page has to go through the
            // navigation path or it draws as a flat page. The page the
            // message names is not written first: a dialog opens over the
            // page on screen.
            this._showPageAsRuntimeWould(msg.pageId || this.currentPage, msg.shows);
            this._settlePreview(msg);
        }
        this._postToParent({ type: 'openavc:editor-ready' });
    }

    /** A Preview just drawn locks and idles as the panel does; one being tried out shows its case instead. */
    _settlePreview(msg) {
        if (this.tryout) {
            this._status.simulated();
            this.tryout.show(msg.showAs);
            return;
        }
        this.lock.reconcile();
        this.resetIdleTimer();
    }

    /** What a definition message says about the view: the grid, the files, the type scale, the theme and its saved count. */
    _takeEditorView(msg) {
        if (typeof msg.showGrid === 'boolean') this._editShowGrid = msg.showGrid;
        // Bumped by the Builder every time a file lands in ui/. It rides on the
        // src of every custom control so a save is visible in the canvas
        // without reloading the IDE.
        if (carries(msg, 'uiFilesVersion')) this._uiFilesVersion = msg.uiFilesVersion;
        // The builder sizes an overlay preview to the overlay box, not the
        // screen, so it hands us the preset's vmin to keep preview type the
        // size it will be at runtime.
        if (carries(msg, 'vmin')) applyVminOverride(msg.vmin);
        // The Theme Studio's working copy of the theme, or word that there is none.
        this.theme.takeWorkingCopy(msg);
        // Bumped by the Builder when a saved theme changed on the server.
        this.theme.takeSavedCount(msg);
        // What a picture of a collection is drawn with: its pages' own themes.
        this.theme.takeGiven(msg.themes);
    }

    /**
     * The Builder moved to a page (editor-page). A page change can move the
     * preview between a full-screen page and an overlay box, which is exactly
     * when the vmin the builder wants us to use changes.
     */
    _takeEditorPage(msg) {
        const repinned = carries(msg, 'vmin');
        const vminMoved = repinned && applyVminOverride(msg.vmin) === true;
        if (!this.editMode) {
            this._reshowPreviewPage(msg.pageId, vminMoved, msg.shows);
            return;
        }
        const moved = !!msg.pageId && msg.pageId !== this.currentPage;
        if (moved) this.currentPage = msg.pageId;
        if (repinned || moved) this.renderCurrentPage();
    }

    /**
     * Preview always rebuilds through the runtime's own path, so a dialog
     * stays a dialog. Going through renderCurrentPage instead would tear it
     * down: that function opens by dismissing every overlay, so a bare vmin
     * nudge used to close an open dialog.
     */
    _reshowPreviewPage(pageId, repinned, shows) {
        const want = pageId || this._previewPageId || this.currentPage;
        const moved = this._subpages.previewAt(want, shows) || want !== this._previewPageId;
        if (repinned || moved) this._showPageAsRuntimeWould(want, shows);
    }

    // --- WebSocket ---

    connect() {
        // A Remote Access session that ended does not come back on a retry:
        // the reconnect scheduled before the probe answered stops here.
        if (this.access.ended) return;
        const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        // `isc`: a linked system's state. A room panel asks for only the keys
        // its pages name (`peers=named`); the Builder's own panel draws
        // unsaved pages, so it takes every one.
        const url = `${protocol}//${location.host}${basePath()}/ws?client=${this.embedded ? "preview" : "panel&peers=named"}&namespaces=device,var,ui,system,plugin,isc`;

        // When embedded in the Programmer IDE, the Programmer's session rides
        // as the socket's subprotocol (modules/session.js offers it) so the
        // handshake authenticates without prompting. A panel opened on its own
        // holds no session and opens the socket with no subprotocol.
        const authProto = typeof window.__openavcGetAuthSubprotocol === 'function'
            ? window.__openavcGetAuthSubprotocol()
            : null;
        this.ws = authProto ? new WebSocket(url, [authProto]) : new WebSocket(url);

        // Connected once the server serves the socket, which it does with its
        // first message (the state snapshot), not when the handshake
        // completes: a server not ready for it (still starting, failed to
        // start, stopping) accepts it and closes it at once with
        // NOT_READY_CLOSE, and the panel must not come up in between.
        let served = false;

        this.ws.onclose = (event) => this._socketClosed(event);

        this.ws.onerror = () => {
            this.ws.close();
        };

        this.ws.onmessage = (event) => {
            if (!served) {
                served = true;
                this._socketServed();
            }
            try {
                const msg = JSON.parse(event.data);
                this.handleMessage(msg);
            } catch (e) {
                console.error('Invalid message:', e);
            }
        };
    }

    /** The server is serving this socket: the panel is connected. */
    _socketServed() {
        this.reconnectDelay = 1000;
        this.reconnectAttempts = 0;
        this.setConnectionStatus(true);
        sayServed(document);
    }

    /** What a closed socket means: a refusal with a reason, or the cloud
     *  ending a Remote Access session, says so in place of the panel; a
     *  device not approved asks again before connecting; a server not ready
     *  for it, or an address that moved to HTTPS, shows its page or is asked
     *  again soon (modules/moved.js, modules/not_ready.js); an address that
     *  now serves only HTTPS says where the panel is served while it keeps
     *  asking; and anything else reconnects, a little later each time, once
     *  the certificate has been met (modules/certificate.js). */
    _socketClosed(event) {
        if (this.access.ended) return;
        const code = event.code;
        this.setConnectionStatus(false);
        this._endAllHolds();
        this.macroRuns.forgetRuns();
        if (this.access.showForClose(code)) return;
        if (code === NOT_APPROVED_CLOSE) {
            // The server took the handshake and then refused this device:
            // not approved, or approval was just revoked. There is nothing
            // to reconnect to until that changes, so ask instead of
            // retrying; the waiting screen shows a new code after a revoke.
            this.reconnectDelay = 1000;
            this.reconnectAttempts = 0;
            this.access.waitForAccess({ afterRefusal: true }).then(() => this.connect());
            return;
        }
        const notReady = afterClose(event, this.embedded);
        if (notReady === SHOW_SERVER_PAGE) {
            this.showServerPage();
            return;
        }
        // A server that said it is not ready answered: no session question.
        if (code !== NOT_READY_CLOSE) this.access.checkSessionAfterDrop();
        this.reconnectAttempts++;
        sayDropped(document, secureAddress(event), this.reconnectAttempts);
        // A start takes seconds; anything else backs off (capped at
        // maxReconnectDelay).
        if (notReady === ASK_AGAIN_SOON) {
            setTimeout(() => this.connect(), STARTING_RETRY_MS);
            return;
        }
        setTimeout(() => afterCertificate(() => this.connect()), this.reconnectDelay);
        this.reconnectDelay = Math.min(this.reconnectDelay * 1.5, this.maxReconnectDelay);
    }

    /** Load this page again. While a start has failed the server answers
     *  every page's address with its own page, and with the panel again once
     *  a start succeeds; once the plain address moved to HTTPS, with the page
     *  that sends it on. */
    showServerPage() {
        location.reload();
    }

    /** Load this page again, to run the panel code the server now serves. */
    loadServedCode() {
        location.reload();
    }

    /** Somebody touching or typing on a panel opened through Remote Access
     *  says so to the session (modules/person_here.js). The Builder's canvas
     *  and Preview hand it to the Programmer that frames them, which says it
     *  for both; a panel on the system's own address says nothing. A control
     *  in a frame counts too (`_personIsHere`). */
    _watchForPerson() {
        if (this.embedded) {
            this._personWatch = watchForPerson(window, () => {
                this._postToParent({ type: PERSON_HERE_TO_BUILDER });
                return true;
            });
        } else if (inRemoteSession()) {
            this._personWatch = watchForPerson(window, () => this.send({ type: PERSON_HERE }));
        }
    }

    /** Send `msg` on the socket; answers whether it left. */
    send(msg) {
        // Edit mode: no WS, bindings must not fire even if pointer events leak through
        if (this.editMode) return false;
        // Which control a failure coming back is about. The error frame carries
        // the sentence and the interaction, not the element, and does not need
        // to: one finger presses one thing at a time, and the only thing this
        // is used for is keeping the message off the control just pressed.
        if (msg && msg.element_id) this._lastTouchedElementId = msg.element_id;
        this.macroRuns.claimFrom(msg);
        if (this.tryout) {
            this.tryout.sent(msg);
            return true;
        }
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(msg));
            return true;
        }
        this._status.unsent(msg?.element_id);
        return false;
    }

    setConnectionStatus(connected) {
        this._status.connection(connected);
        // The server's own word for this is always true: only the panel can
        // say it has lost the server, and what is bound to it draws at once.
        this.state['system.panel_connected'] = connected;
        if (this.snapshotReceived) this.evaluateAllBindings(['system.panel_connected']);
        this._notifyPluginIframes('system.panel_connected', connected);
        if (!connected) {
            // Don't let a previously-scheduled idle timer fire while offline —
            // it would navigate the dead panel and stack a lock screen over the
            // offline overlay. resetIdleTimer re-arms it on reconnect.
            this.lock.stopIdle();
            // Stop any in-flight notification audio; stale chimes on reconnect
            // are worse than missed ones.
            this._sound.stopAll();
        }
    }

    // --- Message Handling ---

    /** A frame from the server, handled by its type (FRAMES); any other type is ignored. */
    handleMessage(msg) {
        const handle = FRAMES.get(msg.type);
        if (typeof handle === 'function') handle(this, msg);
    }

    /** The whole state: drawn at once, and the loading note taken away. */
    _takeSnapshot(msg) {
        this.state = msg.state || {};
        this.snapshotReceived = true;
        this._hideLoadingState();
        this.evaluateAllBindings();
        this._status.simulated();
        // Seed audio dedupe id from current state so we don't replay
        // the most recent sound when (re)connecting.
        this._sound.seed();
    }

    /** State that changed: drawn on the next frame, told to the frames and the sound player. */
    _takeChanges(msg) {
        const changes = msg.changes || {};
        Object.assign(this.state, changes);
        this._scheduleBindingEvaluation(Object.keys(changes));
        if ('system.simulation_active' in changes) {
            this._status.simulated();
        }
        for (const [k, v] of Object.entries(changes)) {
            this._notifyPluginIframes(k, v);
            this._sound.noteChange(k, v);
        }
    }

    /** Keys that went away: drawn again, and the frames told their value is gone. */
    _dropKeys(msg) {
        if (!Array.isArray(msg.keys) || msg.keys.length === 0) return;
        for (const key of msg.keys) {
            delete this.state[key];
        }
        this._scheduleBindingEvaluation(msg.keys);
        if (msg.keys.includes('system.simulation_active')) {
            this._status.simulated();
        }
        // Plugin iframes get a null value notification — preserves
        // their existing contract (they saw value=null before the
        // server emitted explicit state.delete messages).
        for (const key of msg.keys) {
            this._notifyPluginIframes(key, null);
        }
    }

    /**
     * The project the server holds. Embedded iframes take their definition
     * from the parent programmer window via postMessage, so a served one is
     * ignored there and in-flight builder edits aren't clobbered by the
     * last-saved project. All Preview keeps of it is which devices each
     * control's press reaches, which only the server can work out
     * (`ui/action_devices.py`), and, like every panel, how long a queued
     * macro start may wait (`macroRuns.takeServed`).
     *
     * A server that now serves other panel code than this page runs (an
     * update, then the socket coming back) gets the page loaded again rather
     * than its project drawn by code that may not know it
     * (modules/panel_code.js). Not the Builder's frame: the Programmer around
     * it is as old, and draws its own definition.
     */
    _takeDefinition(msg) {
        this.macroRuns.takeServed(msg);
        if (this.embedded) {
            if (!this.editMode) {
                this.availability.takeServed(msg.ui);
                this.availability.markActions();
            }
            return;
        }
        if (this._panelCode.isAnother(msg.panel_code)) {
            this.loadServedCode();
            return;
        }
        this._subpages.takeDefinition(this.uiDef, msg.ui);
        this.uiDef = msg.ui;
        this.uiSettings = msg.ui?.settings || {};
        this._status.choices();
        this._setupViewportListener();
        // The first draw waits for the theme (see drawWhenReady).
        if (this.snapshotReceived) this.theme.drawWhenReady();
        this.lock.reconcile();
        this.resetIdleTimer();
    }

    /**
     * A file in the project's ui/ tree changed. Nothing about the project
     * moved, so no ui.definition follows and the page and each dialog open
     * over it would keep drawing the control the browser already has -- for
     * as long as nobody navigated away and back. The version rides onto each frame's src, so a redraw in
     * place re-fetches, each open dialog opened again.
     *
     * Embedded is the Builder's canvas, which runs its own counter over
     * postMessage and would fight this one. Same reason ui.definition is
     * ignored there.
     */
    _takeFilesVersion(msg) {
        if (this.embedded) return;
        this._uiFilesVersion = msg.version;
        const shown = [this.currentPage, ...this.overlayStack, ...this._subpages.shownPages()];
        if (this.snapshotReceived && shown.some((id) => pageRunsAuthorMarkup(this.uiDef, id))) {
            this.renderCurrentPage({ inPlace: true });
        }
    }

    /**
     * A refusal: logged, said in the failure band, and the control it was
     * about put back.
     *
     * source_type is absent for connection-level errors (rate limit,
     * malformed JSON) -- printing it unconditionally put a literal
     * "undefined" in front of every one of those. The band only ever carries
     * a failure of something somebody did; a frame with no source_type is the
     * connection refusing a message before anything was read off it, and it
     * cannot name what failed because nothing was parsed. "Rate limit
     * exceeded" on a wall panel is a fact about our protocol in front of a
     * room that can do nothing with it, and it displaces the sentence that
     * would have been useful. The revert still runs, which is the half that
     * matters there: the control stops showing a value the device never took.
     */
    _takeRefusal(msg) {
        console.warn(msg.source_type
            ? `[WS Error] ${msg.source_type}: ${msg.message}`
            : `[WS Error] ${msg.message}`);
        if (msg.source_type) this._failureBand.show(msg.message);
        this._revertRefusedInteraction(msg.element_id);
    }

    /**
     * A command's or a state write's answer. A control somebody wrote
     * themselves sends its commands and its writes straight down this socket,
     * and so does the lock on a matrix row, so those failures come back on an
     * ack rather than as an error frame. Same sentence either way, and nobody
     * standing in the room can tell which kind of control they just pressed.
     */
    _takeAck(msg) {
        if (msg.success === false) {
            this._failureBand.show(msg.error);
            this._revertRefusedInteraction(null);
        }
    }

    /**
     * Put the control a refused command came from back to the value the panel
     * knows.
     *
     * A control moves the instant it is touched, before the server has said
     * anything -- that is what makes a panel feel like hardware, and it is
     * right for every command that works. A refused one changes nothing, so
     * there is no state update coming to overwrite the move: the band
     * explaining the failure is gone in five seconds and the control is not,
     * so what survives is the lie. Somebody who walks up afterwards reads a
     * confident, plausible, wrong number -- and on a fader it is a number they
     * act on. Only a reload heals it, and a wall tablet is the one browser
     * that is never reloaded.
     *
     * The rule: after a refusal the control shows exactly what it would show
     * if it had never been touched. That is a re-evaluation against current
     * state, with the memo forgotten first -- the state did not move, so every
     * memoised renderer would decide it has nothing to do and leave the
     * operator's value standing, which is the whole defect.
     *
     * `elementId` comes off the error frame when the server knows which
     * interaction failed. It does not for a connection-level refusal (a rate
     * limit), on a result ack, or on a macro step error, and those fall back to
     * the control last touched -- the same correlation the failure band has
     * always used, and sound for the same reason: every one of them answers a
     * message this panel has just sent.
     *
     * A control the operator still has hold of is left where it is, and there
     * is deliberately no test for that here: each value renderer already
     * refuses to overwrite a live gesture (`handle._dragging`, a slider's
     * `_dragging`, a cursor in a text box) and a second copy of that judgement
     * in this loop is the one that would drift. Nothing is lost by waiting:
     * the release sends again, so a refusal of that send is what puts the
     * control back. A numeric control retaining keyboard focus after release
     * is no longer an active gesture.
     *
     * Turned off (`auto_command_refused`), the control stays where the finger
     * left it and only takes the mark.
     */
    _revertRefusedInteraction(elementId) {
        const id = elementId || this._lastTouchedElementId;
        if (!id) return;
        const copies = this._surfaces.controlsOf(id);
        for (const { el } of copies) markRefused(el);
        if (chosen(this.uiSettings, copies[0]?.elementDef, 'command_refused') !== false) this._redrawElement(id);
    }

    /**
     * Draw every binding of one element again from current state, forgetting
     * what each last drew (a renderer that remembers its last value would
     * otherwise skip the write). Asked by the refusal revert, which needs the
     * element as current state says it should look, whatever is on screen:
     * every copy of it, when a sub-page shows in two containers.
     */
    _redrawElement(id) {
        for (const b of this._surfaces.everyBinding()) {
            if (b.elementDef?.id !== id) continue;
            forgetDrawn(b);
            this._drawBinding(b);
        }
    }

    /**
     * The same for one copy of a control, asked by a cleared `ui.<id>.*`
     * override. Each copy puts back and draws its own overrides in its turn,
     * and its bindings drawn again then would cover the ones another copy
     * still shows.
     */
    _redrawControl(id, control) {
        for (const b of this._surfaces.bindingsOf(id, control)) {
            forgetDrawn(b);
            this._drawBinding(b);
        }
    }

    _hideLoadingState() {
        const loading = document.getElementById('loading-state');
        if (loading) loading.style.display = 'none';
    }

    /** The page's own status (the loading text, the connection pill and the
     *  offline overlay) goes while an access screen covers the panel. */
    _hidePageStatus() {
        this._hideLoadingState();
        if (this.statusEl) this.statusEl.classList.add('hidden');
        const offline = document.getElementById('offline-overlay');
        if (offline) offline.classList.remove('visible');
    }

    /** ...and comes back when it goes: the pill, and the loading text while
     *  nothing has been drawn yet. */
    _showPageStatus() {
        if (this.statusEl) this.statusEl.classList.remove('hidden');
        if (!this.snapshotReceived) {
            const loading = document.getElementById('loading-state');
            if (loading) loading.style.display = 'flex';
        }
    }

    // --- Navigation ---

    navigateToPage(pageId) {
        if (this._followPageCommand(pageId)) return;

        const pages = this.uiDef?.pages || [];
        const targetPage = pages.find(p => p.id === pageId);
        // A sub-page is shown in a Sub-page Container, and no page move
        // lands on one: not a button's, a macro's nor the Programmer's.
        if (!targetPage || isSubpage(targetPage)) return;
        this._leavingFor(pageId);

        if (opensOver(targetPage)) {
            this.renderOverlay(targetPage);
            return;
        }
        // Regular page — remember the current one (so $back can return to it),
        // close all overlays, and switch. Not while going back: that is the
        // walk the history is for.
        if (!this._navigatingBack) rememberPage(this.pageHistory, this.currentPage, pageId);
        this.dismissAllOverlays();
        this.currentPage = pageId;
        this.renderCurrentPage();
    }

    /** A page move is going ahead. The failure message names a press on the
     *  page being left, and the control it was avoiding is about to be gone.
     *  In the Builder's Preview the page moved to is the one it is on, so a
     *  macro's page change the Builder follows is not drawn a second time. */
    _leavingFor(pageId) {
        this._failureBand.dismiss();
        if (this._previewPageId !== null) this._previewPageId = pageId;
    }

    /** `$dismiss` and `$back`, which name no page: true when `pageId` was one of them. */
    _followPageCommand(pageId) {
        // $dismiss — overlay only, no page-history fallback
        if (pageId === DISMISS) {
            this.dismissOverlay();
            return true;
        }
        if (pageId !== BACK) return false;
        // $back — phone-style: if an overlay is open, dismiss it;
        // otherwise pop the page-history stack and go there.
        if (this.overlayStack.length > 0) this.dismissOverlay();
        else this._goBack();
        return true;
    }

    /** `$back` with no overlay open: the page before this one, if there is one. */
    _goBack() {
        const prev = this.pageHistory.pop();
        if (!prev) return; // No history → no-op
        this._navigatingBack = true;
        try { this.navigateToPage(prev); }
        finally { this._navigatingBack = false; }
    }

    /** The overlay on top closes: everything its controls started ends, and its own box animates away. */
    dismissOverlay() {
        const closing = this._surfaces.overlays.pop();
        if (!closing) return;
        // Closing it in preview means the builder's page selection no longer
        // matches what is on screen, so selecting that page again should reopen
        // it rather than read as "already showing".
        if (this._previewPageId === closing.pageId) this._previewPageId = null;
        closing.end();
        for (const node of closing.nodes) closeOverlayFrame(node);
        this._refreshPageNavs();
    }

    /** Every overlay closes at once, newest first, each ending what its controls started. */
    dismissAllOverlays() {
        for (const closing of this._surfaces.overlays.splice(0).reverse()) closing.end();
        // Every overlay box goes now, one still animating away from an
        // earlier close included.
        document.querySelectorAll('.panel-overlay').forEach(el => el.remove());
    }

    /**
     * Open an overlay or a sidebar over the page: a surface of its own on top
     * of the overlay stack, which its controls register on while it draws.
     * One already open, on top or under another, is not opened again: no
     * second copy, and the stack stays as it is. `atOnce`: open already, with
     * no animation in, for an overlay a redraw in place opens again.
     */
    renderOverlay(page, { atOnce = false } = {}) {
        if (this.overlayStack.includes(page.id)) return;
        const overlay = new Surface(page.id);
        const { container, content } = drawOverlayFrame(page, () => this.dismissOverlay());
        overlay.show(container);
        this._surfaces.overlays.push(overlay);

        // The overlay's page runs the same renderer as a full page. Its
        // elements are percentages of the overlay box, exactly like a
        // container's children.
        const pageNode = document.createElement('div');
        pageNode.className = 'panel-page';
        pageNode.style.width = '100%';
        pageNode.style.height = '100%';

        this.theme.drawIn(content, page, () => this._surfaces.drawOn(overlay, () => {
            // A dialog can be hand-written too -- it is the same frame, sized to the
            // overlay box instead of the screen, so refusing it here would be a
            // special case to explain rather than one to write.
            const customFrame = isCustomPage(page) ? this._renderCustomPageFrame(page) : null;
            if (customFrame) pageNode.appendChild(customFrame);
            else this._renderPageElements(page, pageNode);
            this.theme.paintBackground(pageNode, page.background);
        }));

        content.appendChild(pageNode);
        container.appendChild(content);

        // The animation in runs from a style resolved without `active`. A box
        // `active` before it is on the document has none to run, whatever
        // reads its style next (a Container's border, just below).
        if (atOnce) container.classList.add('active');

        // Append to root (on top of everything)
        document.body.appendChild(container);
        applyCoordinateSpaces(pageNode);

        // Keep a newly-opened overlay non-interactive while offline; commands
        // would be silently dropped but local optimistic UI would still flip.
        // setConnectionStatus re-enables overlays on reconnect.
        this._status.overlayOpened(container);

        if (!atOnce) requestAnimationFrame(() => container.classList.add('active'));

        // Evaluate bindings for new elements
        this.evaluateAllBindings();
        this.macroRuns.drawInFlight();
    }

    // --- Layout ---

    /**
     * Draw every element of a page onto a surface, in the arrangement this
     * viewport calls for (modules/layout.js). Shared by full pages and by
     * overlays and sidebars. Returns the layout drawn.
     */
    _renderPageElements(page, surface, opts = {}) {
        const layout = selectLayout(page, viewportOrientation());
        // Which way round the arrangement being drawn is. A tile wall's grid
        // follows it (matrixTileGridShape in modules/matrix.js), and it is the
        // LAYOUT's orientation rather than the viewport's on purpose: a page
        // with no portrait arrangement falls back to its landscape one, and the
        // review measured that arrangement as landscape. The two have to agree.
        this._drawnOrientation = layout.orientation || 'landscape';
        const drawnOn = this._surfaces.drawing;
        drawElementTree(page, layout, surface, {
            ...opts,
            keep: timer => drawnOn.keep(timer),
            element: def => this.renderElement(def),
            visibleWhen: (node, def) => this.registerVisibleWhen(node, def),
        });
        return layout;
    }

    /**
     * Re-render when the glass changes orientation, so a page with a portrait
     * layout picks it up: a redraw in place, each open dialog opened again in
     * its own arrangement for the new way round. Nothing else needs a
     * re-render: percentage geometry reflows on its own.
     */
    _setupViewportListener() {
        if (this._viewportListenerSetup) return;
        this._viewportListenerSetup = true;
        let last = viewportOrientation();
        const onChange = () => {
            const now = viewportOrientation();
            if (now === last) return;
            last = now;
            if (this.uiDef) this.renderCurrentPage({ inPlace: true });
        };
        window.addEventListener('resize', onChange);
        window.addEventListener('orientationchange', onChange);
    }

    // --- Rendering ---

    /**
     * Show a page the way the runtime would, when an embedder names one.
     *
     * The builder hands the preview a page id, and for a regular page setting
     * `currentPage` and re-rendering IS what the runtime does. An overlay is
     * the exception: at runtime it opens through navigateToPage (`opensOver`,
     * modules/pages.js, says which pages do), so assigning currentPage rendered
     * a dialog as a flat page with no backdrop -- and left `overlayStack` empty,
     * so its Cancel button (`$back`) found nothing to dismiss and silently did
     * nothing. The dialog worked on real glass and looked broken in preview,
     * which is the worst way for a test surface to be wrong.
     *
     * An overlay needs something behind it, so a regular page is drawn first.
     * That page is also where `$back` lands, exactly as it would in the field.
     * Edit mode keeps the flat render: authoring a dialog means seeing its
     * contents, not a backdrop.
     */
    _showPageAsRuntimeWould(pageId, shows) {
        // A sub-page is previewed in the container that shows it: the Builder
        // names the page holding it and the switches (ui-builder/previewPlace.ts).
        this._subpages.previewAt(pageId, shows);
        const pages = this.uiDef?.pages || [];
        const target = pages.find(p => p.id === pageId);
        // What the embedder last asked for, which is NOT `currentPage` once an
        // overlay is open -- that holds the page drawn behind it. Without this
        // the next editor-page for the same dialog reads as a move and reopens
        // it, so a vmin nudge or an unrelated edit makes it flicker.
        this._previewPageId = pageId;
        if (!target || !opensOver(target)) {
            this.currentPage = pageId;
            this.renderCurrentPage();
            return;
        }
        const behind = pageBehind(pages, this.currentPage);
        if (behind) {
            this.currentPage = behind.id;
            this.renderCurrentPage();
        }
        this.navigateToPage(pageId);
    }

    /**
     * THE door into a page draw. Every way a page comes to be drawn asks
     * here: a definition (through the theme's first-draw wait), a theme that
     * lands (`_repaint`), the Programmer's messages, a turn of the glass, a
     * page change, the idle return, a ui/ file changing.
     *
     * One draw at a time. A draw asked for while one runs is drawn when that
     * one ends, never inside it: a draw inside a draw would leave two pages
     * stacked in the root, each control bound twice. A theme the draw itself
     * puts on is the exception, since the draw puts it on before it draws a
     * control (`_repaint`).
     *
     * A draw closes every overlay, unless it is a redraw `inPlace`: what the
     * page on screen draws from changed under it (a definition, which is a
     * save or a reconnect; a theme that lands; a turn of the glass; a ui/
     * file). Then the page on screen is drawn again where it stands, with no
     * exit or entry transition and no control animating in, and each overlay
     * that was open is opened again over it, in order and at once, while its
     * page is still there and still opens over the page. What a control was
     * in the middle of goes with the old draw: a digit half typed on a
     * dialog's keypad is not kept. A page standing in for one that went is
     * another page, and arrives the way a page change does.
     *
     * A dialog or sidebar named as the page (a `?page=` link, the idle page)
     * is opened over the page drawn behind it, which becomes the page
     * (`_pageToDraw`), so it is opened once: a later redraw draws that page.
     */
    renderCurrentPage({ inPlace = false } = {}) {
        if (!this.uiDef) return;
        if (this._pageDraw) {
            this._pageDraw.again = true;
            return;
        }
        const reopen = inPlace ? this.overlayStack : [];
        const draw = { again: false, inPlace, opens: null };
        this._pageDraw = draw;
        try {
            do {
                draw.again = false;
                this._drawCurrentPage();
            } while (draw.again);
        } finally {
            this._pageDraw = null;
        }
        this._reopenOverlays(reopen);
        if (draw.opens) this.renderOverlay(draw.opens);
    }

    /** Open again, in order and at once, each overlay of `ids` whose page is still there and still opens over the page. */
    _reopenOverlays(ids) {
        const pages = this.uiDef?.pages || [];
        for (const id of ids) {
            const page = pages.find((p) => p.id === id);
            if (page && opensOver(page)) this.renderOverlay(page, { atOnce: true });
        }
    }

    /**
     * The look changed under the page on screen (a theme landed): a redraw
     * in place. Nothing while no page is up, since the first draw reads the
     * theme anyway, nor while a draw runs: it put this theme on before
     * drawing any control.
     */
    _repaint() {
        if (this._pageDraw || !this._surfaces.page.nodes.length) return;
        this.renderCurrentPage({ inPlace: true });
    }

    /** One draw of the page: what is on screen ends, whatever is drawn next, then the page draws. */
    _drawCurrentPage() {
        // Everything below is about to be replaced, including whatever node an
        // in-place edit was holding.
        this._textEditor.release();
        const page = this._pageToDraw();
        if (!page) {
            this._clearScreen(LEAVE_AT_ONCE);
            this._showNoPages();
            return;
        }
        const motion = this._motionOf(page);
        this.root.style.setProperty('--page-transition-duration', motion.duration + 'ms');
        this._clearScreen(motion, page.id);

        // Apply theme
        this.theme.apply(this.uiDef.settings || {});

        // The project stylesheet goes on after the theme, so an author's rule
        // can override what a theme variable produced.
        this._stylesheet.apply(this.uiDef.custom_css);

        // Make root relative for absolute positioning during transitions
        this.root.style.position = 'relative';
        this.root.style.overflow = 'hidden';

        // The page surface. Elements are absolutely positioned inside it in
        // percentages, so the same design fills any screen of the same shape.
        const surface = this._surfaces.page.show(document.createElement('div'));
        surface.className = 'panel-page';
        if (motion.transition !== 'none') surface.classList.add(`page-enter-${motion.transition}`);

        this.theme.drawIn(surface, page, () => {
            this.theme.paintBackground(surface, page.background);
            this._drawPageContent(page, surface, motion);
        });

        this.root.appendChild(surface);
        applyCoordinateSpaces(surface);
        this.evaluateAllBindings();
        this.macroRuns.drawInFlight();

        // Theme Studio direct manipulation — click any element in the preview
        // to jump to its section in the editor. Hover shows an outline + type label.
        if (this.editMode) {
            const picker = new ThemeStudioPicker(surface, (msg) => this._postToParent(msg));
            this._surfaces.page.onEnd(() => picker.remove());
            this._reportTextDefaults();
        }
    }

    /**
     * How `page` arrives: standing still when a redraw in place draws the
     * page already on screen, with no page transition and no control
     * animating in; otherwise as the project's settings say.
     */
    _motionOf(page) {
        const motion = this._pageMotion();
        if (!this._pageDraw.inPlace || this._surfaces.page.pageId !== page.id) return motion;
        return { ...motion, transition: 'none', entryAnimation: 'none' };
    }

    /** What is on screen ends, whatever is drawn next (`nextPageId`, if any): every overlay, the page (going with `motion`), a matrix's drag line and chooser. */
    _clearScreen(motion, nextPageId = null) {
        // Drawing the page that is already on screen: what can outlast its
        // draw (the page in a Web Page element) is kept for the next one, as
        // is a master's that the next page draws too (`drawnAgainOn`).
        this._redrawing = nextPageId !== null && nextPageId === this._surfaces.page.pageId;
        this._nextPageId = nextPageId;
        try {
            this.dismissAllOverlays();
            this._leavePage(motion, nextPageId);
        } finally {
            this._redrawing = false;
            this._nextPageId = null;
        }
        clearMatrixOverlays();
    }

    /**
     * The page on screen goes: everything its controls started ends now
     * (nothing on it sends once the next page is drawn), and its nodes leave,
     * at once or when its own transition ends. The page about to be drawn
     * (`nextPageId`) gets a surface of its own.
     */
    _leavePage(motion, nextPageId) {
        const leaving = this._surfaces.page;
        leaving.end();
        takeAway(this.root, leaving, motion);
        this._surfaces.page = new Surface(nextPageId);
    }

    /**
     * The page to draw: the current one, else the one standing in for it,
     * made current; null when there are no pages. A dialog or sidebar is
     * opened over the page behind it once that is drawn (`pageOpening`),
     * except on the design canvas, which draws it flat to author it, as it
     * does a sub-page (`pageOnCanvas`).
     */
    _pageToDraw() {
        const pages = this.uiDef.pages || [];
        const { page, over } = this.editMode
            ? { page: pageOnCanvas(pages, this.currentPage), over: null }
            : pageOpening(pages, this.currentPage);
        if (over) this._pageDraw.opens = over;
        if (page) this.currentPage = page.id;
        return page;
    }

    /** A project with no pages at all says so. */
    _showNoPages() {
        this.root.textContent = '';
        const emptyMsg = document.createElement('div');
        emptyMsg.className = 'panel-note';
        emptyMsg.style.cssText = 'padding:2rem;text-align:center;color:var(--panel-text);opacity:0.5;';
        emptyMsg.textContent = 'No panels configured';
        this.root.appendChild(emptyMsg);
    }

    /**
     * How a page arrives: the page transition and the elements' entry
     * animation. Both are off on the design canvas, so the designer isn't
     * fighting re-entry animations on every live-preview rebuild.
     */
    _pageMotion() {
        const settings = this.uiSettings || {};
        const still = this.editMode;
        return {
            transition: still ? 'none' : panelSetting(settings, 'page_transition'),
            duration: panelSetting(settings, 'page_transition_duration'),
            entryAnimation: still ? 'none' : panelSetting(settings, 'element_entry'),
            staggerMs: panelSetting(settings, 'element_stagger_ms'),
            staggerStyle: panelSetting(settings, 'element_stagger_style'),
        };
    }

    /** What draws on a page's surface, in the order that keeps each on top of the last. */
    _drawPageContent(page, surface, motion) {
        // A custom page is the author's own markup filling the screen, so there
        // is no ruler to draw on and nothing to snap to.
        const customFrame = isCustomPage(page) ? this._renderCustomPageFrame(page) : null;
        if (customFrame) {
            // BEFORE the master elements, not after: every child of .panel-page
            // gets the same z-index, so the later sibling wins, and a full-box
            // frame appended last would paint over every master element on the
            // page. A master nav bar is how somebody gets off a custom page.
            surface.appendChild(customFrame);
        } else if (this.editMode && this._editShowGrid !== false) {
            // Design-time snap overlay. The grid is a ruler now rather than a
            // container, so this only draws where things will snap to -- showing
            // or hiding it moves nothing.
            drawSnapRuler(page, surface);
        }

        this._drawMasters(page, surface);

        if (!customFrame) this._renderPageElements(page, surface, motion);
        this._noteEmptyPage(page, surface);
    }

    /**
     * A page nobody has put anything on says so, in the room's own terms.
     * Deliberately says nothing about the Programmer: this same document is
     * what a wall panel shows, and on a kiosk display the reader is an end
     * user who has no business being sent to the IDE. Not in edit mode -- the
     * Builder canvas embeds this page with `edit=1`, and an empty page there
     * is an author one drop away from their first control.
     */
    _noteEmptyPage(page, surface) {
        if (this.editMode || !pageDrawsNothing(page, this.uiDef?.master_elements)) return;
        const notice = document.createElement('div');
        notice.className = 'panel-page-empty panel-note';
        notice.textContent = 'This page has no controls yet.';
        surface.appendChild(notice);
    }

    /**
     * Master elements come before the page's own, so DOM order alone keeps
     * them behind. They used to carry an inline z-index for that, which also
     * dropped them behind the page's gradient layer. On a custom page that
     * puts them AFTER the frame, which is the other half of the same rule:
     * they draw over the author's markup, and are the way off it.
     */
    _drawMasters(page, surface) {
        for (const mEl of (this.uiDef.master_elements || [])) {
            if (!masterDrawsOn(mEl, page)) continue;
            this._drawnOrientation = masterOrientation(mEl, viewportOrientation());
            const el = this.renderElement(mEl);
            if (!el) continue;
            el.dataset.elementType = mEl.type;
            const node = placeElement(el, masterPlacement(mEl, viewportOrientation()), mEl);
            this.registerVisibleWhen(node, mEl);
            surface.appendChild(node);
        }
    }

    /**
     * Tell the Builder what size each element's text STARTS at, in rem
     * (`startingTextSizes` in modules/builder_link.js says how it is read),
     * and which words can be edited in place. The Style panel shows the size
     * as the Font Size placeholder; the Builder keeps no copy of the panel's
     * default, so this message is how it knows.
     */
    _reportTextDefaults() {
        if (window.parent === window) return;
        const rootPx = parseFloat(getComputedStyle(document.documentElement).fontSize);
        if (!rootPx) return;
        // Which elements have text an author can edit in place, and why the
        // others drawing words cannot be. Without the second, a double-click on
        // a button whose label a script is setting is a silent no-op. Runs
        // after evaluateAllBindings, so the records have settled.
        const { editableText, textRefusals } = this._textEditor.offers(this.root);
        const fontSizeRem = startingTextSizes(this.root, rootPx);
        this._postToParent({
            type: 'openavc:editor-text-defaults', fontSizeRem, editableText,
            textRefusals,
        });
    }

    /**
     * Register a visible_when binding for an element if it has one.
     * Call this after renderElement() for every element placed on a page.
     */
    registerVisibleWhen(el, element) {
        const binding = visibilityOf(element);
        if (!binding) return;
        this.bindings.push({
            type: 'visible_when',
            element: el,
            elementDef: element,
            binding,
        });
    }

    renderElement(element) {
        // A control with a live name is drawn as if the name were its label
        // (modules/live_name.js).
        const drawn = namedDefinition(element, this.state);
        const el = this._renderElementOfType(drawn);
        if (!el) return el;
        for (const naming of [followName(el, drawn, element), followRows(el, drawn, element)]) {
            if (naming) this.bindings.push(naming);
        }
        // Every control is in the map: a macro or script can override any of
        // them (ui.<id>.*), and the same entry is where the unavailable marks,
        // a running macro's busy state and a press's failure claim find it.
        if (element.id) this.elementMap[element.id] = { el, elementDef: drawn };
        markControl(el, element, this.uiSettings, this.editMode);
        return el;
    }

    /** The control drawn by its type's renderer (modules/dispatch.js); an unknown type is logged and draws nothing. */
    _renderElementOfType(element) {
        const render = RENDERERS.get(element.type);
        if (typeof render === 'function') return render(this, element);
        console.warn('Unknown element type:', element.type);
        return null;
    }

    /** End a button's hold-repeat: a held button sends its press on a timer
     *  until it is released, or its surface ends. */
    _endHold(elementId) {
        if (this.holdTimers[elementId]) {
            clearInterval(this.holdTimers[elementId]);
            delete this.holdTimers[elementId];
        }
        if (this._holdEnds[elementId]) {
            this._holdEnds[elementId]();
            delete this._holdEnds[elementId];
        }
    }

    /** End every hold-repeat. A press can lose its release: the panel goes to
     *  the background, its socket drops (and the panel stops taking
     *  touches), or a screen covers the panel; a new page drawn ends the
     *  holds on the page it replaces. A timer left running would go on
     *  pressing the button. */
    _endAllHolds() {
        for (const id of Object.keys({ ...this.holdTimers, ...this._holdEnds })) this._endHold(id);
    }

    renderButton(element) {
        const el = document.createElement('button');
        el.type = 'button';
        el.className = 'panel-element panel-button';
        el.textContent = element.label || '';
        el.dataset.elementId = element.id;
        this._textEditor.recordSource(el, ['label']);
        el._baseAccessibleName = element.label || element.id;
        el.setAttribute('aria-label', el._baseAccessibleName);

        // Its themed style, then its face (modules/button.js).
        const themedStyle = this.theme.styleFor('button', element.style);
        applyStyle(el, themedStyle);
        if (!showsWords(element)) {
            // The label still exists in data and is still the accessible name,
            // but nothing is on screen to put a caret in.
            this._textEditor.recordSource(el, null);
        }
        drawFace(el, element, themedStyle);

        // What a press sends, in its mode (modules/press.js).
        const press = pressOf(element);
        attachPress(el, element, press, this._pressHost());

        // Appearance (state-driven look) binding
        if (element.bindings?.show?.look) {
            this.bindings.push({
                type: 'feedback',
                element: el,
                elementDef: element,
                binding: element.bindings.show.look,
            });
        } else if (press.mode === 'toggle') {
            // A toggle button's own indication. Registered ONLY when the
            // element has no look binding of its own: that binding is the
            // author saying what this button looks like, and two bindings
            // writing one element's colour and label is how the two drift
            // into disagreeing.
            this.bindings.push({
                type: 'toggle_look',
                element: el,
                elementDef: element,
                binding: press.toggleLook,
            });
        }

        return el;
    }

    /** What a button's press borrows from the panel, each at call time: its
     *  send, its state, whether a key's reading can be believed for the
     *  control (the judgment its light is drawn by), and a hold timer that
     *  ends when it is let go or the surface it was drawn on ends. */
    _pressHost() {
        const surface = this._surfaces.drawing;
        return {
            send: (msg) => this.send(msg),
            read: (key) => this.state[key],
            readingOffline: (elementDef, key) => this.availability.readingOffline({ elementDef, binding: { key } }),
            repeat: (elementId, ms, fn) => {
                this._endHold(elementId);
                this.holdTimers[elementId] = setInterval(fn, ms);
                this._holdEnds[elementId] = surface.onEnd(() => this._endHold(elementId));
            },
            endHold: (elementId) => this._endHold(elementId),
        };
    }

    renderLabel(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-label';
        el.dataset.elementId = element.id;

        this._writeLabelText(el, element);
        applyStyle(el, this.theme.styleFor(element.type, element.style));
        drawIcon(el, element);

        // Text binding (the label's value)
        if (element.bindings?.show?.value) {
            const textBinding = element.bindings.show.value;
            if (textBinding.source === 'macro_progress') {
                // Macro progress label: show step descriptions while macro runs
                this.bindings.push({
                    type: 'macro_progress',
                    element: el,
                    elementDef: element,
                    binding: textBinding,
                });
                // Set initial idle text
                this.macroRuns.showIdle(el, textBinding);
            } else {
                this.bindings.push({
                    type: 'text',
                    element: el,
                    elementDef: element,
                    binding: textBinding,
                });
            }
        }

        // Appearance (state-driven look) binding, same as a button's. A label
        // showing a device's status wants the words and the colour to track the
        // state -- ONLINE in green, OFFLINE in red -- and before this the only
        // ways to get that were two stacked labels with opposite visible_when,
        // or a button dressed up to look like a label.
        if (element.bindings?.show?.look) {
            this.bindings.push({
                type: 'label_look',
                element: el,
                elementDef: element,
                binding: element.bindings.show.look,
            });
        }

        return el;
    }

    /** A Label's own text, as rich text where its style keeps spacing. */
    _writeLabelText(el, element) {
        const text = element.text || '';
        if (element.style?.white_space) {
            el.innerHTML = richText(text);
        } else {
            el.textContent = text;
        }
        // Rich or not, what the author owns is the source string -- markup and
        // all -- so the path is the same and the editor reveals `**bold**`.
        this._textEditor.recordSource(el, ['text']);
    }

    /** The same on a Label already drawn, its icon beside it and a faded background picture left behind it. */
    _drawLabelText(el, element) {
        if (this._textEditor.holds(el)) return;
        const layer = fadedLayerOf(el);
        this._writeLabelText(el, element);
        drawIcon(el, element);
        if (layer) el.prepend(layer);
    }

    renderStatusLed(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-status-led';
        el.dataset.elementId = element.id;

        // Apply theme element_defaults so wrapper bg / border / radius pick
        // up the theme. Without this, status_led ignored theme styling.
        applyStyle(el, this.theme.styleFor('status_led', element.style));

        const dot = document.createElement('div');
        dot.className = 'led-dot';
        el.appendChild(dot);

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'label', 'led-label'));

        // Color binding (status LED look)
        if (element.bindings?.show?.look) {
            this.bindings.push({
                type: 'color',
                element: dot,
                elementDef: element,
                binding: element.bindings.show.look,
            });
        }

        return el;
    }

    renderSlider(element) {
        const slider = new SliderControl(element, this._levelHost(element.id));
        const el = document.createElement('div');
        el.className = 'panel-element panel-slider' + (slider.vertical ? ' panel-slider-vertical' : '');
        el.dataset.elementId = element.id;

        // The theme's element_defaults style the wrapper: background, border,
        // radius, shadow.
        const themedSliderStyle = this.theme.styleFor('slider', element.style);
        applyStyle(el, themedSliderStyle);

        // Thumb size: per-element value wins, otherwise theme element_default, otherwise 44.
        el.style.setProperty(
            '--thumb-size',
            (element.thumb_size ?? themedSliderStyle.thumb_size ?? 44 / REM_BASE_PX) + 'rem',
        );

        if (hasCaption(element)) el.appendChild(this._caption(el, element));
        slider.mount(el);
        el._rename = (label) => slider.rename(label);

        // Value binding (read; two-way when show.value.write_back)
        const valueBinding = element.bindings?.show?.value;
        if (valueBinding) {
            this.bindings.push({
                type: 'slider_value',
                element: slider.input,
                elementDef: element,
                binding: valueBinding,
                _slider: slider,
            });
        }

        return el;
    }

    /** A Color Picker (modules/color_picker.js): a color area, a brightness bar and swatches, whichever it is set to draw. */
    renderColorPicker(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-color-picker';
        el.dataset.elementId = element.id;
        // The end of a drag asks whether the device a binding reads is reachable.
        let valueOf = null;
        let levelOf = null;
        const picker = new ColorPicker(
            element,
            this._levelHost(element.id, () => valueOf),
            this._levelHost(element.id, () => levelOf, 'ui.brightness'),
        );
        applyStyle(el, this.theme.styleFor(element.type, element.style));
        picker.mount(el, hasCaption(element) ? this._caption(el, element) : null);
        el._rename = (label) => picker.rename(label);

        const { value, brightness } = element.bindings?.show || {};
        const drawn = { element: el, _picker: picker };
        valueOf = this._bindReading({ type: 'color_picker_value', elementDef: element, binding: value, ...drawn });
        levelOf = this._bindReading({
            type: 'color_picker_brightness', elementDef: element, binding: picker.dimmer && brightness, ...drawn,
        });
        return el;
    }

    /** Register what a control reads into one slot, or nothing for a slot that is not bound. */
    _bindReading(reading) {
        if (!reading.binding) return null;
        this.bindings.push(reading);
        return reading;
    }

    evaluateColorPickerValue(b) {
        this._evaluatePickerReading(b, (raw, offline) => b._picker.show(raw, offline));
    }

    evaluateColorPickerBrightness(b) {
        this._evaluatePickerReading(b, (raw, offline) => b._picker.showLevel(raw, offline));
    }

    /** Hand a Color Picker a reading that changed, unless a finger is on it. */
    _evaluatePickerReading(b, show) {
        const raw = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        if (b._picker.held) return;
        if (b._lastRaw === raw && b._lastOffline === offline) return;
        b._lastRaw = raw;
        b._lastOffline = offline;
        show(raw, offline);
    }

    /**
     * What a slider, a fader or a Color Picker borrows from the panel, read
     * when called (the state object is replaced on a full update), and the surface it is drawn
     * on, which keeps its timers and ends its drag. `bindingOf` gives the
     * control's value binding once it is registered; a slider never asks
     * whether its device is reachable. `type` is the message a value goes in.
     */
    _levelHost(elementId, bindingOf = () => null, type = 'ui.change') {
        const surface = this._surfaces.drawing;
        return {
            read: (key) => this.state[key],
            sendValue: (value) => this.send({ type, element_id: elementId, value }),
            keepTimer: (timer) => surface.keep(timer),
            onEnd: (fn) => surface.onEnd(fn),
            design: () => this.editMode,
            marksNoValue: () => this.availability.standsInForNoValue(elementId),
            offline: () => {
                const binding = bindingOf();
                return !!binding && this.availability.readingOffline(binding);
            },
        };
    }

    renderPageNav(element) {
        const el = document.createElement('button');
        el.type = 'button';
        el.className = 'panel-element panel-page-nav';
        el.dataset.elementId = element.id;

        // Its name and its press (modules/nav.js).
        drawNavFace(el, element, {
            wordsFrom: (node) => this._textEditor.recordSource(node, ['label']),
            // The server replies with ui.navigate to this panel only. Moving
            // here too opens overlays twice and consumes two Back steps. All
            // moves use the reply handler, including $back.
            go: (pageId) => this.send({ type: 'ui.page', page_id: pageId }),
        });

        applyStyle(el, this.theme.styleFor(element.type, element.style));
        drawIcon(el, element);

        // Appearance, and lit while its page is showing. One binding and one
        // evaluator for both, because both write the same colours.
        if (element.target_page) {
            if (element.bindings?.show?.look) {
                this.bindings.push({
                    type: 'nav_look',
                    element: el,
                    elementDef: element,
                    binding: element.bindings.show.look,
                });
            } else if (element.highlight_current) {
                // Nothing to read from state: drawn when the page changes and
                // never on a state batch, which an empty key list matches none of.
                this.bindings.push({
                    type: 'nav_look',
                    element: el,
                    elementDef: element,
                    binding: { _keys: [] },
                });
            }
        }
        return el;
    }

    /**
     * Redraw every Page Nav after an overlay closes. Opening one evaluates
     * everything, and a page change renders everything again, but closing one
     * re-renders nothing under it, so a tab to the overlay would stay lit.
     */
    _refreshPageNavs() {
        for (const b of this._surfaces.everyBinding()) {
            if (b.type === 'nav_look') this._drawBinding(b);
        }
        this.evaluateUiOverrides();
    }

    renderSelect(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-select';
        el.dataset.elementId = element.id;

        if (hasCaption(element)) el.appendChild(this._caption(el, element));

        // Per-option colours from show.look.style_map (the Builder's Appearance card).
        const lookBinding = element.bindings?.show?.look;
        const styleMap = lookBinding && lookBinding.style_map ? lookBinding.style_map : null;
        const select = drawSelect(this._choiceHost(), element.id, element.options || [], styleMap);
        el.appendChild(select);
        el._showRows = (rows) => renameOptions(select, rows);
        applyStyle(el, this.theme.styleFor(element.type, element.style));

        // Value binding (read; two-way when show.value.write_back)
        const valueBinding = element.bindings?.show?.value;
        if (valueBinding) {
            this.bindings.push({
                type: 'select_value',
                element: select,
                elementDef: element,
                binding: valueBinding,
            });
        }

        // Appearance binding: the control takes the colors of the option
        // matching the bound key's current value.
        if (lookBinding && lookBinding.key && styleMap) {
            this.bindings.push({
                type: 'select_look',
                element: el,
                select,
                elementDef: element,
                binding: lookBinding,
            });
        }

        return el;
    }

    renderTextInput(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-text-input';
        el.dataset.elementId = element.id;

        if (hasCaption(element)) el.appendChild(this._caption(el, element));

        const input = drawTextInput(this._choiceHost(), element.id, element.placeholder || '');
        el.appendChild(input);
        applyStyle(el, this.theme.styleFor(element.type, element.style));

        const valueBinding = element.bindings?.show?.value;
        if (valueBinding) {
            this.bindings.push({
                type: 'text_input_value',
                element: input,
                elementDef: element,
                binding: valueBinding,
            });
        }

        return el;
    }

    renderImage(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-image';
        el.dataset.elementId = element.id;

        showPicture(el, element, element.src);
        applyStyle(el, this.theme.styleFor(element.type, element.style));

        // Appearance: a picture per state, so a variable a script sets (the
        // season, the room's mode) changes what the Image shows. The pictures
        // are named in the look itself, never read out of a variable, so the
        // asset check still sees every one of them.
        this._registerPictureLook({
            type: 'image_look', element: el, elementDef: element, binding: element.bindings?.show?.look,
        });

        return el;
    }

    /** Follow a binding the element has; nothing for one it was not given. */
    _register(entry) {
        if (entry.binding) this.bindings.push(entry);
    }

    /** Follow a picture-per-state look, its pictures fetched ahead. */
    _registerPictureLook(entry) {
        if (!entry.binding) return;
        this._register(entry);
        this._preloadStatePictures(entry.binding);
    }

    /**
     * Fetch every picture a look can show (`lookPictures`, modules/looks.js),
     * once, so a state change swaps an Image's picture or a Container's
     * background at once instead of leaving it blank while it downloads.
     */
    _preloadStatePictures(look) {
        for (const ref of lookPictures(look)) {
            const probe = new Image();
            probe.src = assetUrl(ref);
        }
    }

    renderCameraPreset(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-button';
        el.dataset.elementId = element.id;

        if (element.preset_number != null) {
            // Preserve the newline so the preset number sits on its own line.
            el.style.whiteSpace = 'pre-line';
            el.style.lineHeight = '1.15';
        }
        el.textContent = presetWords(element)[0];

        applyStyle(el, this.theme.styleFor(element.type, element.style));
        drawIcon(el, element);

        // A tap, as a button's is pressed and let go (modules/press.js).
        attachPress(el, element, pressOf(element), this._pressHost());

        if (element.bindings?.show?.look) {
            this.bindings.push({
                type: 'feedback',
                element: el,
                elementDef: element,
                binding: element.bindings.show.look,
                ownWords: presetWords,
            });
        }

        return el;
    }

    // --- List ---

    renderList(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-list';
        el.dataset.elementId = element.id;

        // Merge theme element_defaults so `item_bg` / `item_active_bg` from
        // the theme actually drive list row colors. Reading raw element.style
        // here was a long-standing bug — theme edits looked dead because
        // only per-element overrides won.
        const style = this.theme.styleFor('list', element.style);
        applyStyle(el, style);

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'list-label'));

        const list = new ListControl(this._choiceHost(), element, el, style);
        el._showRows = (rows) => list.showOwn(rows);

        // State-driven items binding
        const itemsBinding = element.bindings?.show?.items;
        if (itemsBinding) {
            this.bindings.push({
                type: 'list_items',
                element: el,
                elementDef: element,
                binding: itemsBinding,
                _list: list,
            });
        }

        // Selection binding (the list's value)
        const selBinding = element.bindings?.show?.value;
        if (selBinding) {
            this.bindings.push({
                type: 'list_selected',
                element: el,
                elementDef: element,
                binding: selBinding,
                _list: list,
            });
        }

        return el;
    }

    evaluateListItems(b) {
        const { renderItems, staticItems } = b._list;
        const keyPattern = b.binding.key_pattern || '';
        const found = keyPattern ? rowsFromState(this.state, keyPattern) : [];
        b._list.isFilled = found.length > 0;
        // The list's own items when the pattern finds nothing.
        const items = found.length > 0 ? found : staticItems;
        const hash = JSON.stringify(items);
        if (b._lastItemsHash === hash) return;
        b._lastItemsHash = hash;
        renderItems(items);
    }

    evaluateListSelected(b) {
        const value = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        showListSelection(b._list, value, offline);
    }

    // --- Matrix ---

    /**
     * A routing matrix (modules/matrix.js draws and updates it). The panel
     * puts the element and its caption down, lends the matrix a host, and
     * registers one binding for every key the matrix reads.
     */
    renderMatrix(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-matrix';
        el.dataset.elementId = element.id;
        // Merge theme element_defaults so crosspoint colors come from the
        // theme, not just per-element overrides.
        const style = this.theme.styleFor('matrix', element.style);
        const matrix = createMatrix(element, style, this._matrixHost(element));
        applyStyle(el, style);

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'matrix-label'));
        matrix.mount(el);
        // A drag-to-route still in progress when its surface ends sends nothing.
        this._surfaces.drawing.onEnd(() => { if (el._matrixDragCleanup) el._matrixDragCleanup(); });

        // The keys are listed by name rather than as a glob. The incremental
        // state.update filter matches on a prefix, and a concrete key is its
        // own prefix.
        const watched = matrix.watchedKeys();
        if (watched.length) {
            this.bindings.push({
                type: 'matrix_routes',
                element: el,
                elementDef: element,
                binding: { _patterns: watched },
                _matrix: matrix,
            });
        }
        return el;
    }

    /**
     * What a matrix borrows from the panel. The functions read and send at
     * call time, never captured: the state object is replaced wholesale on a
     * full update. The two values are the drawing's, fixed when it is drawn.
     */
    _matrixHost(element) {
        return {
            read: (key) => this.state[key],
            send: (frame) => this.send(frame),
            // A lock's state.set and a preset's macro.execute name no element,
            // so this is the only place that knows which control a refusal of
            // either would be about -- same rule as the custom-control bridge.
            sendOwn: (frame) => this.send({ ...frame, element_id: element.id }),
            offline: (key) => this.availability.keyOffline(key),
            orientation: this._drawnOrientation,
            remPx: REM_BASE_PX,
        };
    }

    evaluateMatrixRoutes(b) {
        const matrix = b._matrix;
        matrix.update(this.availability.markMatrixRows(matrix, b.elementDef));
    }

    // --- Gauge ---

    renderGauge(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-gauge';
        el.dataset.elementId = element.id;

        // The theme's element_defaults give gauge_color and gauge_bg_color.
        const gauge = new GaugeControl(element, this.theme.styleFor('gauge', element.style), this._displayDecimals(element));
        gauge.mount(el);

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'gauge-label'));

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        this._register({
            type: 'gauge_value', element: el, elementDef: element, binding: element.bindings?.show?.value, _gauge: gauge,
        });

        return el;
    }

    evaluateGaugeValue(b) {
        const raw = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        // Memoize: skip if unchanged (also short-circuits the undefined steady state)
        if (b._lastGaugeRaw === raw && b._lastGaugeOffline === offline) return;
        b._lastGaugeRaw = raw;
        b._lastGaugeOffline = offline;
        b._gauge.show(raw, offline, chosen(this.uiSettings, b.elementDef, 'no_value') !== false);
    }

    // --- Level Meter ---

    renderLevelMeter(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-level-meter';
        el.dataset.elementId = element.id;

        // The theme's element_defaults give the green_to / yellow_to thresholds.
        const meter = new LevelMeterControl(element, this.theme.styleFor('level_meter', element.style));
        el.classList.add(meter.horizontal ? 'horizontal' : 'vertical');

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'meter-label'));

        meter.mount(el);

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        this._register({
            type: 'level_meter_value', element: el, elementDef: element, binding: element.bindings?.show?.value, _meter: meter,
        });

        return el;
    }

    evaluateLevelMeterValue(b) {
        const raw = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        if (b._lastMeterRaw === raw && b._lastMeterOffline === offline) return;
        b._lastMeterRaw = raw;
        b._lastMeterOffline = offline;
        b._meter.show(raw, offline);
    }

    // --- Fader ---

    renderFader(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-fader';
        el.dataset.elementId = element.id;

        // The theme's element_defaults style the wrapper (bg_color, border,
        // padding, shadow) and say whether it shows its value and its scale.
        const style = this.theme.styleFor('fader', element.style);
        // Filled in below when the fader has a value binding: the end of a
        // drag asks whether that binding's device is reachable.
        let faderBinding = null;
        const fader = new FaderControl(element, style, this._levelHost(element.id, () => faderBinding));
        el.classList.add(fader.horizontal ? 'horizontal' : 'vertical');
        applyStyle(el, style);

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'fader-label'));
        fader.mount(el);
        el._rename = (label) => fader.rename(label);

        // Value binding for state updates
        const valueBinding = element.bindings?.show?.value;
        if (valueBinding) {
            faderBinding = {
                type: 'fader_value',
                element: el,
                elementDef: element,
                binding: valueBinding,
                _fader: fader,
            };
            this.bindings.push(faderBinding);
        }

        return el;
    }

    // The fixed decimal count an element asked for in its readout, or null when
    // the author said nothing (each element type decides its own default from
    // that). Held to the project schema's bound on display_decimals through
    // its table (modules/project_values.js): a Builder draft reaches the panel
    // without the loader, and toFixed throws past 100, so a stray value can't
    // throw part-way through a render pass and leave the page half drawn.
    _displayDecimals(elementDef) {
        return boundedNumber('UIElement', 'display_decimals', elementDef?.display_decimals);
    }

    evaluateFaderValue(b) {
        const raw = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        // Connectivity is part of the memo: the value can be identical either
        // side of a device going away, and what it is worth is not.
        if (b._lastFaderRaw === raw && b._lastFaderOffline === offline) return;
        b._lastFaderRaw = raw;
        b._lastFaderOffline = offline;
        b._fader.show(raw, offline);
    }

    // --- Group ---

    renderGroup(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-group';
        el.dataset.elementId = element.id;

        const labelPos = element.label_position || 'top-left';

        if (hasCaption(element)) {
            el.appendChild(placeGroupCaption(this._caption(el, element, 'div', 'group-label'), labelPos));
        }

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        // Appearance: the frame's colour or background picture per state (a
        // divisible space in use, an alarm zone gone red).
        this._registerPictureLook({
            type: 'group_look', element: el, elementDef: element, binding: element.bindings?.show?.look,
        });
        return el;
    }

    // --- Sub-page Container ---

    /**
     * A box that shows one sub-page, switched by `ui.subpage`
     * (modules/subpage.js). The box is the container's own: its style, and
     * its colour or background picture per state, as a group's.
     */
    renderSubpageContainer(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-subpage';
        el.dataset.elementId = element.id;

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        this._registerPictureLook({
            type: 'group_look', element: el, elementDef: element, binding: element.bindings?.show?.look,
        });

        const box = document.createElement('div');
        box.className = 'subpage-host';
        el.appendChild(box);
        this._subpages.open({
            id: element.id,
            defaultPage: element.default_page,
            fit: chosenWord('UIElement', 'subpage_fit', element.subpage_fit),
        }, box);
        return el;
    }

    /**
     * Draw a sub-page's content into its container's box: its own background
     * when it or its own theme sets one, then the author's markup for a custom page, else its
     * elements in the arrangement this viewport calls for. No master element
     * draws here: they belong to the page the container is on.
     */
    _drawSubpage(page, node) {
        this.theme.drawIn(node, page, () => this._drawSubpageContent(page, node));
    }

    _drawSubpageContent(page, node) {
        this.theme.paintSubpageBackground(node, page);
        const customFrame = isCustomPage(page) ? this._renderCustomPageFrame(page) : null;
        if (customFrame) {
            node.appendChild(customFrame);
            return;
        }
        // The arrangement drawn is the sub-page's while it draws, and the
        // host's again for whatever the host draws after this container.
        const hostOrientation = this._drawnOrientation;
        this._renderPageElements(page, node);
        this._drawnOrientation = hostOrientation;
    }

    /**
     * A switch drew a sub-page into each of `boxes`, on a page already on
     * the document: what a page draw does once its page is attached.
     */
    _afterSubpageSwitch(boxes) {
        for (const box of boxes) applyCoordinateSpaces(box);
        this.evaluateAllBindings();
        this.macroRuns.drawInFlight();
    }

    // --- Clock ---

    renderClock(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-clock';
        el.dataset.elementId = element.id;

        const clock = new ClockControl(element, (key) => this.state[key], this._clocks);
        clock.mount(el);

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        this._clocks.add(el, clock, this._surfaces.drawing);
        return el;
    }

    // --- Keypad ---

    renderKeypad(element) {
        const el = document.createElement('div');
        el.className = 'panel-element panel-keypad';
        el.dataset.elementId = element.id;

        const surface = this._surfaces.drawing;
        const keypad = new KeypadControl(element, {
            send: (frame) => this.send(frame),
            keepTimer: (timer) => surface.keep(timer),
            icon: (name) => iconNode(name),
        });

        applyStyle(el, this.theme.styleFor(element.type, element.style));

        if (hasCaption(element)) el.appendChild(this._caption(el, element, 'div', 'keypad-label'));

        keypad.mount(el);
        return el;
    }

    // --- Iframe elements: plugin panels and custom controls ---
    //
    // Two element types render an author's own web page inside one element's
    // box, drawn and bridged by one frame (modules/frames.js). Each renderer
    // says only where its page comes from, what it may see on its own, and
    // (for a plugin) whether it needs an auth token for its own routes.

    renderPluginElement(element) {
        const pluginId = element.plugin_id;
        const pluginType = element.plugin_type;

        // Validate pluginId/pluginType format (alphanumeric, underscores, hyphens only)
        const validIdPattern = /^[a-zA-Z0-9_-]+$/;
        if (!pluginId || !pluginType || !validIdPattern.test(pluginId) || !validIdPattern.test(pluginType)) {
            return framePlaceholder(this._frameHost(), element, { styleType: 'plugin', label: 'Plugin element (unconfigured)' });
        }

        // Sandbox + allow attributes are 'allow-scripts' / none by default.
        // A plugin's panel_elements entry can opt into extra tokens via
        // `sandbox_permissions` and `allow_features`; the server has already
        // filtered both lists against per-field whitelists, so we trust
        // whatever comes back from /api/plugins/extensions.
        const extDef = this._pluginExtensions[pluginId]?.[pluginType];
        const sandboxTokens = ['allow-scripts'];
        for (const t of (extDef?.sandbox_permissions || [])) {
            if (!sandboxTokens.includes(t)) sandboxTokens.push(t);
        }

        return drawFrame(this._frameHost(), element, {
            className: 'panel-plugin',
            styleType: 'plugin',
            src: `${basePath()}/api/plugins/${encodeURIComponent(pluginId)}/panel/${encodeURIComponent(pluginType)}.html`,
            sandboxTokens,
            allowFeatures: extDef?.allow_features || [],
            config: element.plugin_config || {},
            loadingText: 'Loading plugin...',
            placeholderLabel: 'Plugin',
            placeholderDetail: `${pluginId} / ${pluginType}`,
            pluginId,
            extAuth: !!extDef?.ext_auth,
            // A plugin has a server-side half publishing into its own
            // namespace, and reaches that with no grant at all -- it is the
            // plugin's own data. Anything beyond it is granted per element,
            // exactly like a custom control's.
            ownNamespace: pluginNamespace(pluginId),
        });
    }

    renderCustomElement(element) {
        // The file is a relative path inside the project's ui/ tree, written by
        // the Builder from what is actually on disk. Reject anything that isn't
        // one rather than building a URL out of it.
        const file = String(element.custom_file || '');
        if (!file || file.startsWith('/') || file.includes('..') || file.includes('\\')) {
            return framePlaceholder(this._frameHost(), element, { styleType: 'custom', label: 'Custom control (no file chosen)' });
        }
        const src = file.split('/').map(encodeURIComponent).join('/');
        // The designer re-renders this page whenever the author saves a file
        // into ui/, and the browser would otherwise hand back the copy it
        // already has. The version rides in from the Builder; at runtime there
        // is none and the URL is the plain one.
        const bust = this._uiFilesVersion ? `?v=${encodeURIComponent(this._uiFilesVersion)}` : '';

        return drawFrame(this._frameHost(), element, {
            className: 'panel-custom',
            styleType: 'custom',
            src: `${basePath()}/api/projects/default/ui/${src}${bust}`,
            // The one iframe type that runs in the designer. It is the control
            // the integrator is writing right now, so a grey box is the wrong
            // answer: it draws, it is themed, and it is the size they gave it.
            // Nothing it sends reaches the room -- send() refuses in edit mode,
            // and edit mode has no socket to refuse into.
            liveInEditMode: true,
            // Named so a failure message can say which file, not which element.
            fileLabel: file,
            // Nothing but allow-scripts, and no opt-in. The per-plugin escape
            // hatch exists because a plugin is reviewed code with a manifest the
            // server has filtered; a file dropped into ui/ is neither.
            sandboxTokens: ['allow-scripts'],
            allowFeatures: [],
            config: element.custom_config || {},
            loadingText: 'Loading...',
            placeholderLabel: 'Custom control',
            placeholderDetail: file,
            pluginId: null,
            extAuth: false,
            // A custom control has no namespace of its own: everything it sees
            // and everything it sends comes from the grant on the element.
            ownNamespace: null,
        });
    }

    // --- Web Page: a page from another address, in a frame with no bridge (modules/web.js) ---

    renderWebElement(element) {
        const el = drawWebPage(this._webHost(element), element);
        if (element.bindings?.show?.value) {
            this.bindings.push({
                type: 'web_url',
                element: el,
                elementDef: element,
                binding: element.bindings.show.value,
            });
        }
        return el;
    }

    /** The key a Web Page element's show.value names changed: the element shows what state names now. */
    evaluateWebUrl(b) {
        showCurrentAddress(b.element);
    }

    /** What a Web Page element asks of the panel (modules/web.js), read when
     *  it asks, and the surface it is drawn on, which ends it. */
    _webHost(element) {
        const app = this;
        const surface = this._surfaces.drawing;
        return {
            onEnd: (fn) => surface.onEnd(fn),
            state: () => app.state,
            pageAddress: () => location.href,
            themedStyle: (type, style) => app.theme.styleFor(type, style),
            watch: (iframe) => app._webWatch.watch(iframe),
            keeps: (iframe) => keepsFrame(
                app._redrawing === true || drawnAgainOn(app.uiDef, element, app._nextPageId),
                app._startingOver === true, app._webWatch.used(iframe),
            ),
        };
    }

    /** Somebody is at the panel, by a sign that reached no listener of its
     *  own: a touch inside a frame (a Web Page, a custom control, a plugin's
     *  element), or a message from a control's frame while they are in it. */
    _personIsHere() {
        this.resetIdleTimer();
        this._personWatch?.seen();
    }

    /** Is the person actually in this frame right now?
     *
     *  The browser is the only thing that can answer: clicking or tapping into
     *  an iframe moves `document.activeElement` to it out here, even though
     *  nothing about the event itself crosses. That is the whole guard on a
     *  frame's idle reset (modules/frames.js) -- a message from a frame the user is not in must not
     *  count, or a control left running in a corner keeps a wall panel awake
     *  and unlocked all night. Wrapped because `document.activeElement` is not
     *  guaranteed to exist in every embedding host. */
    _frameHasFocus(iframe) {
        try {
            return !!iframe && document.activeElement === iframe;
        } catch {
            return false;
        }
    }

    /** A custom PAGE is a custom control sized to the page.
     *
     *  Same frame, same sandbox, same bridge, same grant -- the only difference
     *  is the box, and `placeElement` with no placement is already the full
     *  box. The synthetic element carries the page's own id, so the state
     *  pushes, the failure strip and `openavc:init`'s elementId all name the
     *  page. A second renderer here is how one of the two quietly loses a
     *  guard, which is the reason the plugin and control paths were
     *  collapsed into one to begin with. */
    _renderCustomPageFrame(page) {
        const asElement = {
            id: page.id,
            type: 'custom',
            custom_file: page.custom_file,
            custom_config: page.custom_config || {},
            grant: page.grant,
        };
        const el = this.renderCustomElement(asElement);
        if (!el) return null;
        el.dataset.elementType = 'custom';
        // Fills the screen, so it keeps square corners -- the rounded radius
        // every element carries would clip the author's own page.
        el.classList.add('panel-custom-page');
        return placeElement(el, null, asElement);
    }

    /** What a list, a dropdown or a text field asks of the panel (modules/list.js,
     *  modules/fields.js), read when it asks (tests replace `send` on the app),
     *  and the surface it is drawn on, which keeps its timers. */
    _choiceHost() {
        const app = this;
        const surface = this._surfaces.drawing;
        return {
            get state() { return app.state; },
            send: (msg) => app.send(msg),
            keepTimer: (timer) => surface.keep(timer),
            remBasePx: REM_BASE_PX,
        };
    }

    /** What a frame asks of the panel (modules/frames.js), read when it asks
     *  (tests replace these on the app), and the surface it is drawn on, which
     *  ends its listener and its status waiter. */
    _frameHost() {
        const app = this;
        const surface = this._surfaces.drawing;
        return {
            onEnd: (fn) => surface.onEnd(fn),
            get state() { return app.state; },
            get editMode() { return app.editMode; },
            get handlers() { return app._pluginMessageHandlers; },
            get frameStatus() { return app._frameStatus; },
            send: (msg) => app.send(msg),
            touched: (elementId, node) => {
                app._lastTouchedElementId = elementId;
                app._landedOn.node = node;
            },
            watch: (iframe) => app._controlWatch.watch(iframe),
            noteActivity: (iframe) => {
                if (app._frameHasFocus(iframe)) app._personIsHere();
            },
            fetchToken: (pluginId) => app._fetchPluginExtToken(pluginId),
            postToParent: (msg) => app._postToParent(msg),
            themedStyle: (type, style) => app.theme.styleFor(type, style),
            register: (id, entry) => { surface.elementMap[id] = entry; },
        };
    }

    // Send state update to plugin iframes
    _notifyPluginIframes(key, value) {
        pushToFrames(this._surfaces.everyControl(), key, value);
    }

    // --- Bindings ---

    _scheduleBindingEvaluation(keys) {
        // Batch multiple state updates into a single rAF evaluation
        if (!this._pendingBindingKeys) {
            this._pendingBindingKeys = new Set(keys);
            this._bindingRafId = requestAnimationFrame(() => {
                const batchedKeys = [...this._pendingBindingKeys];
                this._pendingBindingKeys = null;
                this._bindingRafId = null;
                this.evaluateAllBindings(batchedKeys);
            });
        } else {
            for (const k of keys) this._pendingBindingKeys.add(k);
        }
    }

    /**
     * Draw a button's words, or take them off where its display mode draws
     * none. Only the text goes: the picture layer and an icon are children of
     * their own. `words` is [text, where an edit of it goes], or null to leave
     * the words as they are.
     */
    _drawButtonWords(element, elementDef, words) {
        if (!showsWords(elementDef)) {
            removeWords(element);
            this._textEditor.recordSource(element, null);
        } else if (words) {
            this._setLabelText(element, ...words);
        }
    }

    /**
     * Draw again the icon a look names, else the control's own, beside the
     * words: drawIcon (modules/words.js) rebuilds the icon and text layout from the
     * words on the control, so they are written first, and takes the last
     * state's icon away when neither names one. With no look (`appearance`
     * null) the control's own definition is drawn as it is.
     */
    _drawLookIcon(element, elementDef, appearance) {
        // The layout is rebuilt around the node the words sit in, so an edit
        // in flight holds it as it holds the words (_setLabelText): the node
        // the caret is in stays, and the edit's own keys still reach it.
        if (this._textEditor.holds(element)) return;
        drawIcon(element, appearance ? this._withLookIcon(elementDef, appearance) : elementDef);
    }

    /** The control with the icon and icon colour a look names in place of its own. */
    _withLookIcon(elementDef, appearance) {
        return {
            ...elementDef,
            icon: appearance.icon || elementDef.icon,
            icon_color: appearance.icon_color || elementDef.icon_color,
        };
    }

    evaluateAllBindings(changedKeys = null) {
        if (changedKeys) this.macroRuns.moved(changedKeys);
        // Which devices just changed reachability: a binding reading one of
        // them is drawn again even though its own key did not move.
        const flipped = devicesFlipped(changedKeys);
        for (const b of this._surfaces.everyBinding()) {
            try {
                if (changedKeys && !changeReaches(b, changedKeys, flipped)) continue;
                this._evaluateBinding(b);
            } catch (e) {
                console.error('Binding error:', e);
            }
        }

        // Controls whose ACTIONS cannot land. Not a binding, so it is not in
        // the loop above.
        this.availability.markActions();

        // Apply ui.* state overrides (set by macros/scripts)
        // These take priority over feedback bindings for direct control.
        this.evaluateUiOverrides();
    }

    /** Draw one binding from current state; one that fails is logged, and the others still draw. */
    _drawBinding(b) {
        try { this._evaluateBinding(b); }
        catch (e) { console.error('Binding error:', e); }
    }

    /**
     * Draw one binding from current state, by its type's evaluator
     * (modules/dispatch.js); a type with no evaluator draws nothing.
     *
     * Shared with the refusal revert, which needs exactly this and none of the
     * incremental filtering around it. Each renderer protects active gestures.
     */
    _evaluateBinding(b) {
        const evaluate = EVALUATORS.get(b.type);
        if (typeof evaluate === 'function') evaluate(this, b);
    }

    /** Draw every control's ui.<id>.* overrides from current state (modules/overrides.js). */
    evaluateUiOverrides() {
        this._overrides.apply(this._surfaces.everyControl());
    }

    /**
     * Show or hide a control by its visible_when, unless a ui.<id>.visible
     * override is set, which wins (modules/visibility.js).
     */
    evaluateVisibleWhen(b) {
        drawShown(b.element, visibleOverride(b.elementDef, this.state), b.binding, this.state);
    }

    /**
     * A label's state-driven look: colour from the matching state, and its
     * words too when that state names them.
     *
     * Deliberately NOT evaluateFeedback, which is the button's. That one also
     * re-applies frameless chrome, retints an image layer, swaps a per-state
     * button_image and rebuilds an icon+text layout -- none of which a label
     * has, and all of which would become properties a label is documented as
     * reading. This does the two things a label wants and nothing else.
     *
     * When a state names no label of its own, the text is left exactly as it
     * was. A button falls back to its own `label` field there, but a label
     * draws `text` and may also carry a show.value binding that owns what it
     * says -- so the fallback would either write a field this element never
     * draws, or clobber a bound value a moment after it arrived. Colour still
     * tracks the state in that case.
     */
    evaluateLabelLook(b) {
        const { element, elementDef, binding } = b;
        const stateValue = this.state[binding.key];
        const baseStyle = elementDef.style || {};

        const offline = this.availability.markReading(b);
        if (offline) {
            // Back to the label's own colours and its own words, asserting no
            // state. Where a `show.value` binding owns the text instead, it is
            // left alone: that binding has its own unknown form and writing
            // here would clobber it a moment after it arrived.
            clearStateColours(element, baseStyle);
            applyStyle(element, this.theme.styleFor(elementDef.type, baseStyle, element));
            if (!elementDef.bindings?.show?.value) {
                this._setLabelText(element, ...wordsWhileAway(elementDef.text, lookNamesWords(binding)));
            }
            return;
        }

        const { appearance, wordsPath } = withTwoStateWords(binding, pickLook(binding, stateValue));

        clearStateColours(element, this.theme.styleFor(elementDef.type, baseStyle, element));
        applyStyle(element, this.theme.styleFor(elementDef.type, { ...baseStyle, ...appearance }, element));

        if (appearance.label != null) {
            this._setLabelText(element, String(appearance.label), wordsPath);
        } else if (liveNameOf(elementDef)) {
            // Nothing else owns its words, so they go back to its name.
            this._drawLabelText(element, elementDef);
        }
        // No other `else`: when a state names no label (none, or null) the text is left exactly as it
        // was, and so is the record of where it came from. That is precisely
        // why the source is recorded on write rather than re-derived -- nothing
        // here could work out what is on screen.
    }

    /**
     * An Image's state-driven look: the matching state's picture, and its
     * colours.
     *
     * Its own evaluator rather than the button's, which also re-applies
     * frameless chrome, retints an artwork layer and redraws words and an
     * icon -- none of which an Image has. This does the two things an Image
     * wants and nothing else.
     *
     * A state that names no picture shows the Image's own `src`, and so does
     * a device that cannot be reached: no state is claimed while the device
     * behind the key is away, the rule every other look follows.
     */
    evaluateImageLook(b) {
        const { element, elementDef, binding } = b;
        const rest = this.theme.styleFor(elementDef.type, elementDef.style || {}, element);

        const offline = this.availability.markReading(b);

        const appearance = offline ? {} : pickLook(binding, this.state[binding.key]).appearance;

        clearStateColours(element, rest);
        applyStyle(element, { ...rest, ...appearance });
        showPicture(element, elementDef, appearance.button_image || elementDef.src);
    }

    /**
     * A Page Nav's look: its Appearance state, and lit while its page is on
     * this panel's screen.
     *
     * Its own evaluator rather than the button's, which also redraws artwork,
     * display modes and frameless chrome that a Page Nav does not have. Lit
     * is the accent a lit toggle wears, drawn over the state's colours; the
     * words and the icon still come from the state. A device that cannot be
     * reached takes the state away and leaves lit alone: which page is
     * showing is still true.
     */
    evaluateNavLook(b) {
        const { element, elementDef, binding } = b;
        const rest = this.theme.styleFor(elementDef.type, elementDef.style || {}, element);
        const offline = this.availability.markReading(b);
        const look = navLook(binding, this.state[binding.key], offline);

        const lit = showsItsPage(elementDef, this.currentPage, this.overlayStack);
        clearStateColours(element, rest);
        applyStyle(element, {
            ...rest, ...look.appearance, ...(lit ? litStyle(elementDef.style, element) : {}),
        });
        markCurrent(element, lit);

        // Words and icon only where a look can change them. A nav that only
        // lights keeps what it drew, so a `ui.<id>.label` a script set is not
        // written over on every page change.
        if (!binding.key) return;
        const [words, path] = navWords(elementDef, look);
        this._setLabelText(element, words, path);
        this._drawLookIcon(element, elementDef, look.appearance);
    }

    /**
     * A Container's look: the matching state's colours, and its picture drawn
     * as the frame's background the way the Container's own background
     * picture is (its size, position and opacity apply).
     *
     * A device that cannot be reached puts the Container back on its own look
     * and claims no state, the rule every other look follows. It does NOT take
     * the unavailable mark the other controls take, only the device's word
     * (`data-presence`): that mark drains colour
     * with a filter, and on a container the filter reaches every control
     * inside it, including ones bound to a variable that is still true.
     */
    evaluateGroupLook(b) {
        const { element, elementDef, binding } = b;
        const rest = this.theme.styleFor(elementDef.type, elementDef.style || {}, element);

        const appearance = this.availability.markReading(b)
            ? {}
            : pickLook(binding, this.state[binding.key]).appearance;

        const style = { ...rest, ...appearance };
        if (appearance.button_image) style.background_image = appearance.button_image;
        clearStateColours(element, rest);
        applyStyle(element, style);
        // A faded picture is a layer of its own: a state with no picture
        // takes it away.
        if (!style.background_image) dropFadedBackground(element);
    }

    /**
     * A control's words when its live name changes (modules/live_name.js):
     * the caption, or the control's own words with whatever else writes them
     * (a look, a toggle's two words) drawn again over them, so a state's own
     * words still win.
     */
    evaluateLiveName(b) {
        if (!takeName(b, this.state)) return;
        const { element, elementDef } = b;
        if (element._captionNode) {
            this._renameCaption(element, elementDef.label);
            return;
        }
        this._drawOwnWords(element, elementDef);
        const drawn = this._surfaces.bindingsOf(elementDef.id, this._surfaces.controlOf(b));
        for (const other of drawn.filter((one) => one !== b)) {
            forgetDrawn(other);
            this._drawBinding(other);
        }
    }

    /** A caption under new words, and the control beside it, which a screen reader calls by them. */
    _renameCaption(element, label) {
        if (!this._textEditor.holds(element)) showWords(element._captionNode, label);
        element._rename?.(label);
    }

    /** A Dropdown's choices or a List's typed rows, when one of their live names changes. */
    evaluateLiveRows(b) {
        const rows = takeRows(b, this.state);
        if (rows) b.element._showRows(rows);
    }

    /** The words of a control that is its words (a button, a camera preset, a page nav, a Label), at rest. */
    _drawOwnWords(element, elementDef) {
        if (elementDef.type === 'label') {
            this._drawLabelText(element, elementDef);
            return;
        }
        if (elementDef.type === 'page_nav') {
            this._setLabelText(element, navFaceWords(elementDef), ['label']);
            nameNav(element, elementDef);
        } else if (elementDef.type === 'camera_preset') {
            this._setLabelText(element, ...presetWords(elementDef));
        } else {
            // A button that shows no words is still called by them.
            element._baseAccessibleName = elementDef.label || elementDef.id;
            nameAfterWords(element, elementDef.label);
            this._drawButtonWords(element, elementDef, ownWords(elementDef));
        }
        this._drawLookIcon(element, elementDef, null);
    }

    evaluateFeedback(b) {
        const { element, elementDef, binding } = b;
        // The words the control draws of its own: a camera preset's renderer
        // says how they are made, and a button's are its label.
        const own = b.ownWords ? b.ownWords(elementDef) : ownWords(elementDef);
        const offline = this.availability.markReading(b);
        if (offline) {
            this._drawButtonClaimingNoState(element, elementDef, own);
            return;
        }

        const look = pickLook(binding, this.state[binding.key]);
        const rest = this.theme.styleFor(elementDef.type, elementDef.style || {}, element);
        const style = { ...rest, ...look.appearance };
        repaint(element, elementDef, rest, style);
        redrawPicture(element, elementDef, look.appearance.button_image, style.bg_color);
        this._drawButtonWords(element, elementDef, lookWords(elementDef, binding, look, style, own));
        this._drawLookIcon(element, elementDef, look.appearance);
    }

    /**
     * No state is asserted while the device is unreachable: the button goes
     * back to its own look, its own words, its own icon and picture. This is
     * the mute button that was photographed drawing its not-muted face over a
     * muted amplifier -- a null child key resolves to `default_state`, so
     * "unknown" was being rendered as whatever state was nominated as the
     * default.
     *
     * A state's colours go first: applyStyle only ever writes a property it has
     * a value for, so a MUTED button staying red for an amplifier nobody can
     * reach would be the same fault, one property further down. And a state's
     * WORD is a claim as much as its colour: a button with no name of its own
     * is left blank rather than still reading MUTED. `words` are the control's
     * own, the ones its look goes back to.
     */
    _drawButtonClaimingNoState(element, elementDef, words) {
        const own = elementDef.style || {};
        repaint(element, elementDef, own, this.theme.styleFor(elementDef.type, own, element));
        this._drawButtonWords(element, elementDef, words);
        this._drawLookIcon(element, elementDef, null);
        redrawPicture(element, elementDef, null, own.bg_color);
    }

    /**
     * A toggle button's own indication: whether the thing it toggles is on.
     *
     * Toggle mode used to be a DISPATCH rule and never a display rule --
     * `toggle_key` was read in the press handler, to pick between `ui.press`
     * and `ui.toggle_off`, and nowhere else. So a mute button configured
     * exactly the way the Builder invites ("Toggle: on/off based on current
     * state", a state key, a value that means on, and a live "Current: true
     * ON" badge under it) muted the amplifier every time and drew the same
     * pixels either way. A mute, power or mic toggle with no indication is
     * the commonest control on an AV panel, and the wall is where the
     * indication matters more than the press.
     *
     * Two halves, and the first is a documented contract rather than a new
     * idea: `on_label` / `off_label` are written up in the project format and
     * in the UI Builder guide as changing the button text per state, and
     * nothing here read them. The second is the look, for the toggle that
     * names no labels -- which is nearly all of them, since the Builder only
     * offered those two fields to control surfaces.
     *
     * What it draws:
     *   on      -- the accent, filled, with a text colour computed to read on
     *              it, plus `on_label` where one is set
     *   off     -- the button's own look and its own label (or `off_label`)
     *   offline -- the same as off, asserting nothing, per the rule the rest
     *              of this renderer follows: an unreachable device's last
     *              known state is not a state to draw
     *
     * A `show.look` binding takes the whole job instead (see renderButton) --
     * this never runs beside one.
     */
    evaluateToggleLook(b) {
        const { element, elementDef, binding } = b;
        const baseStyle = elementDef.style || {};

        const offline = this.availability.markReading(b);

        const on = toggleLit(binding, this.state[binding.key], offline);

        // Going off drops the lit colours first, or a button whose own style
        // names none stays lit for good.
        const style = this.theme.styleFor(elementDef.type, on
            ? { ...baseStyle, ...litStyle(elementDef.style, element) }
            : baseStyle, element);
        repaint(element, elementDef, baseStyle, style);
        // Frameless and image buttons take their fill from artwork, so the
        // class is the whole indication there: an outline, which no inline
        // write of ours ever clobbers.
        element.classList.toggle('toggle-on', on);
        redrawPicture(element, elementDef, null, style.bg_color);

        // The words, only where the author asked for them. A toggle that names
        // neither label keeps whatever it is already showing: rewriting the
        // label every pass would fight a `ui.<id>.label` override and rebuild
        // an icon layout for nothing.
        if (toggleNamesWords(binding) && showsWords(elementDef)) {
            const [words, path] = toggleWords(elementDef, binding, on, offline);
            this._setLabelText(element, words, path);
            this._drawLookIcon(element, elementDef, null);
        }
    }

    /**
     * Draw a label's bound value (modules/label.js), unless an edit in flight
     * holds the words. What was written last is kept on the binding, so a
     * batch that leaves the words as they were rewrites nothing.
     */
    evaluateText(b) {
        const { element, elementDef, binding } = b;
        const value = this.state[binding.key];
        const offline = this.availability.markReading(b);
        const unreported = chosen(this.uiSettings, elementDef, 'no_value') === false ? '' : undefined;
        const [text, path] = valueWords(binding, value, offline, { decimals: this._displayDecimals(elementDef), unreported });
        if (this._textEditor.holds(element)) return;
        this._textEditor.recordSource(element, path);
        if (b._lastText === text) return;
        b._lastText = text;
        if (elementDef?.style?.white_space) {
            element.innerHTML = richText(text);
        } else {
            element.textContent = text;
        }
    }

    evaluateColor(b) {
        const { element, binding } = b;
        const offline = this.availability.markReading(b);
        // An unreachable device lights nothing. A status LED holding its last
        // colour is the smallest and most persuasive of these lies -- it is the
        // control an integrator puts on a page precisely to be glanced at.
        const value = this.state[binding.key];
        const noReading = nothingToShow(value, offline);
        const colorMap = binding.map || {};
        const defaultColor = binding.default || '#9E9E9E';
        const color = noReading ? defaultColor : mapColor(colorMap, value, defaultColor);

        element.style.backgroundColor = color;
        element.style.color = color;
        // Treat all off-like values as inactive, not just the literal string
        // 'off' — 0 / false / '' / '0' / 'false' from a device should not light
        // the LED's active/glow treatment.
        const isOff = noReading || value === false || value === 0 ||
            (typeof value === 'string' && ['', 'off', 'false', '0', 'no'].includes(value.trim().toLowerCase()));
        element.classList.toggle('active', !isOff);

        // Add glow effect for active states
        if (color !== defaultColor) {
            element.style.boxShadow = `0 0 0.7143rem ${color}`;
        } else {
            element.style.boxShadow = '0 0 0.4286rem rgba(0,0,0,0.3)';
        }
    }

    evaluateSliderValue(b) {
        // Don't yank the thumb out from under an operator who is actively
        // dragging it when a device echo or another panel's change arrives.
        // A native range input keeps keyboard focus after pointer release or
        // a committed arrow-key change. Focus alone must not suppress later
        // readings or disconnection feedback; only an active drag does.
        if (b.element._dragging) return;
        const rawValue = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        if (b._lastSliderRaw === rawValue && b._lastSliderOffline === offline) return;
        b._lastSliderRaw = rawValue;
        b._lastSliderOffline = offline;
        b._slider.show(rawValue, offline);
    }

    evaluateSelectValue(b) {
        const value = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        showSelectValue(b.element, value, offline);
    }

    // Select appearance (show.look.style_map): the control takes the colors
    // configured for the option matching the bound key's current value.
    evaluateSelectLook(b) {
        const stateValue = this.state[b.binding.key];
        const styleMap = b.binding.style_map || {};
        const offline = this.availability.markReading(b);
        showSelectLook(b.select, styleMap, stateValue, offline);
    }

    evaluateTextInputValue(b) {
        // Don't overwrite if user is actively editing (prevents cursor loss)
        if (document.activeElement === b.element) return;
        const value = this.state[b.binding.key];
        const offline = this.availability.markReading(b);
        showTextValue(b.element, value, offline);
    }

    // --- Lock and idle (modules/lock.js) ---

    /** Somebody used the panel: the idle timer starts again. Frames, the
     *  activity listeners and an unlock all come here, and tests replace it. */
    resetIdleTimer() {
        this.lock.resetIdle();
    }

    /** Back to the idle page, overlays closed and the history of the last
     *  person's navigation forgotten, every Sub-page Container on its Default
     *  Sub-page and a Web Page somebody used loaded afresh at its own address
     *  -- unless the panel is already there with nothing to put back. An idle
     *  page that is a dialog opens over the home page (`pageOpening`). */
    _returnToIdlePage(idlePage) {
        const untouched = !this._subpages.backToDefaults() && !this._webWatch.anyUsed();
        const pages = this.uiDef?.pages || [];
        if (untouched && showsOpening(pages, idlePage, this.currentPage, this.overlayStack)) return;
        const stays = idlePage === this.currentPage;
        this.dismissAllOverlays();
        this.currentPage = idlePage;
        this.pageHistory = [];
        this._startingOver = true;
        try {
            this.renderCurrentPage({ inPlace: stays });
        } finally {
            this._startingOver = false;
            this._webWatch.forgetUse();
        }
    }

    // --- Helpers ---

    /**
     * Write a control's words (modules/words.js), unless an edit in flight
     * holds them. Live state keeps arriving while somebody types -- the
     * canvas seeds the real room's state and re-sends it on every repost --
     * and a write here would wipe the caret, or worse, swap the slot being
     * edited out from under it.
     *
     * `path` names the authored field this text came from, for the in-place
     * editor. Every caller passes one, or null where the words are not
     * authored anywhere (see `recordSource` in modules/text_edit.js).
     */
    _setLabelText(el, text, path) {
        if (this._textEditor.holds(el)) return;
        showWords(el, text);
        if (path !== undefined) this._textEditor.recordSource(el, path);
    }

    /**
     * The caption a control carries, its `label` in a `tag` of `className`,
     * returned for the renderer to place. Recorded as the words an in-place
     * edit or a `ui.<id>.label` override changes: the field is the in-place
     * editor's (modules/text_edit.js), and the node is kept on the control as
     * `_captionNode` because a caption is not findable by class
     * (`overrideWordsNode` in modules/overrides.js).
     */
    _caption(el, element, tag = 'label', className = '') {
        const label = document.createElement(tag);
        if (className) label.className = className;
        // One that waits for a name takes no room until it has one.
        if (liveNameOf(element)) label.classList.add('live-caption');
        label.textContent = element.label;
        this._textEditor.recordSource(el, ['label']);
        el._captionNode = label;
        this._textEditor.markCaption(label);
        return label;
    }
}

// Start the app
const app = new PanelApp();
// Expose for iframe debugging and programmer integration (read-only intent)
window.__openavcPanel = app;
document.addEventListener('DOMContentLoaded', () => app.start());
