// GENERATED FILE - DO NOT EDIT.
// Rendered from the project models (openavc/core/project_loader.py) and the
// page rules (openavc/ui/page_rules.py).
// Regenerate with:  python -m openavc.core.project_values_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// What a project value may hold and what a blank one is, by the model and the
// field the project schema declares it on: `default` is what the schema stores
// for a blank one, `min` and `max` the range it takes (both ends included),
// `integer` that it refuses a fraction, `finite` that it refuses a value that
// is no finite number (NaN or infinity). For text, `max_length` is the most
// characters it takes and `digits` that it takes the digits 0 to 9 and nothing
// else. A value outside its range or shape fails the whole project save.
// `blank_from` says what a blank one draws when another setting decides it:
// that setting's value names it (null: that value draws none), and a value not
// named, a blank one included, reads as the one `otherwise` names. A key inside a field (`style.cell_size`) with
// `zero_is_blank` reads a 0 as a blank one, the control drawing its own size,
// never as a size of 0. A key inside `bindings` is a press's timing in
// milliseconds, on the press's first action; one that is no number above 0
// (not written, 0, a negative one, words) is its `default`. A fixed-choice field lists its `words`, and any other
// word, a blank one included, reads as the one `otherwise` names (null: as
// nothing). Such a word is kept as written, never refused.
//
// PAGE_RULES says what a page is: `page_types` the types this release draws,
// `opens_over` those that open over the page on screen in a box of their own,
// and `unknown_type_reads_as` what any other type, or none, reads as. A
// master's `pages` of `every_page` draws on every page. `navigation_words` are
// the moves the panel makes itself, by name (`back` closes the overlay on top
// or goes back a page, `dismiss` only closes the overlay), and a target
// starting with `navigation_prefix` names no page. `overlay_box` is the box,
// as percentages of the screen, each type that opens over draws in for a side
// it leaves blank; a sidebar is always `sidebar_height` tall.
//
// COLOR_PICKER, from the Color Picker's layout (openavc/ui/color_picker.py), is
// what one with no swatches written draws (`default_swatches`), how many the
// Builder adds at most, when its box counts as a wide one (`wide_from`), how
// many swatches are one line, and the size each of its parts keeps.

export const PROJECT_VALUES = {
  "DriverDependency": {
    "source": {
      "default": "",
      "words": [
        "builtin",
        "community",
        "plugin",
        "unknown",
        ""
      ],
      "otherwise": "unknown"
    }
  },
  "ElementAutomatic": {
    "macro_running": {
      "default": null,
      "words": [
        "pulse",
        "wheel",
        "progress",
        "off"
      ],
      "otherwise": "pulse"
    }
  },
  "Layout": {
    "orientation": {
      "default": "landscape",
      "words": [
        "landscape",
        "portrait"
      ],
      "otherwise": null
    }
  },
  "MacroConfig": {
    "overlap": {
      "default": "allow",
      "words": [
        "skip",
        "queue",
        "allow"
      ],
      "otherwise": "allow"
    },
    "cooldown_seconds": {
      "default": 0,
      "min": 0,
      "finite": true,
      "integer": false
    }
  },
  "MacroStep": {
    "panels": {
      "default": null,
      "words": [
        "all",
        "pressed",
        "named"
      ],
      "otherwise": "all"
    },
    "on_timeout": {
      "default": null,
      "words": [
        "fail",
        "continue"
      ],
      "otherwise": "fail"
    },
    "severity": {
      "default": null,
      "words": [
        "info",
        "warning",
        "error",
        "critical"
      ],
      "otherwise": "warning"
    }
  },
  "MonitorConfig": {
    "display_decimals": {
      "default": null,
      "min": 0,
      "max": 20,
      "integer": true
    },
    "duration_seconds": {
      "default": 0,
      "finite": true,
      "integer": false
    }
  },
  "OverlayConfig": {
    "width": {
      "default": null,
      "min": 5,
      "max": 100,
      "integer": false
    },
    "height": {
      "default": null,
      "min": 5,
      "max": 100,
      "integer": false
    }
  },
  "PageBackground": {
    "image_opacity": {
      "default": 1.0,
      "finite": true,
      "integer": false
    },
    "image_size": {
      "default": "cover",
      "words": [
        "cover",
        "contain",
        "stretch"
      ],
      "otherwise": "cover"
    }
  },
  "Placement": {
    "x": {
      "default": 0.0,
      "finite": true,
      "integer": false
    },
    "y": {
      "default": 0.0,
      "finite": true,
      "integer": false
    },
    "w": {
      "default": 100.0,
      "finite": true,
      "integer": false
    },
    "h": {
      "default": 100.0,
      "finite": true,
      "integer": false
    }
  },
  "PluginDependency": {
    "source": {
      "default": "",
      "words": [
        "community",
        "unknown",
        ""
      ],
      "otherwise": "unknown"
    }
  },
  "SnapConfig": {
    "x": {
      "default": 8.333333333333334,
      "finite": true,
      "integer": false
    },
    "y": {
      "default": 12.5,
      "finite": true,
      "integer": false
    }
  },
  "TriggerConfig": {
    "type": {
      "words": [
        "schedule",
        "state_change",
        "event",
        "startup"
      ],
      "otherwise": null
    },
    "delay_seconds": {
      "default": 0,
      "min": 0,
      "finite": true,
      "integer": false
    },
    "debounce_seconds": {
      "default": 0,
      "min": 0,
      "finite": true,
      "integer": false
    },
    "cooldown_seconds": {
      "default": 0,
      "min": 0,
      "finite": true,
      "integer": false
    },
    "overlap": {
      "default": "skip",
      "words": [
        "skip",
        "queue",
        "allow"
      ],
      "otherwise": "skip"
    }
  },
  "UIElement": {
    "display_decimals": {
      "default": null,
      "min": 0,
      "max": 20,
      "integer": true
    },
    "subpage_fit": {
      "default": null,
      "words": [
        "fill",
        "contain"
      ],
      "otherwise": "fill"
    },
    "sandbox_permissions": {
      "default": null,
      "words": [
        "allow-forms",
        "allow-modals",
        "allow-popups",
        "allow-same-origin"
      ],
      "otherwise": null
    },
    "web_page_width": {
      "default": null,
      "min": 200,
      "max": 8000,
      "integer": true
    },
    "web_page_height": {
      "default": null,
      "min": 200,
      "max": 20000,
      "integer": true
    },
    "web_zoom": {
      "default": null,
      "min": 100,
      "max": 1000,
      "integer": true
    },
    "web_left": {
      "default": null,
      "min": 0,
      "max": 20000,
      "integer": true
    },
    "web_top": {
      "default": null,
      "min": 0,
      "max": 20000,
      "integer": true
    },
    "picker_shape": {
      "default": null,
      "words": [
        "wheel",
        "rectangle"
      ],
      "otherwise": "wheel"
    },
    "format": {
      "default": null,
      "blank_from": {
        "clock_mode": {
          "time": "h:mm A",
          "date": "MMM D, YYYY",
          "datetime": "MMM D, YYYY h:mm A",
          "countdown": null,
          "elapsed": null,
          "meeting": null
        }
      },
      "otherwise": "time"
    },
    "bindings.do.press.hold_repeat_ms": {
      "default": 200
    },
    "bindings.do.press.hold_threshold_ms": {
      "default": 500
    },
    "style.cell_size": {
      "zero_is_blank": true
    }
  },
  "UIPage": {
    "page_type": {
      "default": "page",
      "words": [
        "page",
        "overlay",
        "sidebar",
        "subpage"
      ],
      "otherwise": "page"
    },
    "render_mode": {
      "default": "elements",
      "words": [
        "elements",
        "custom"
      ],
      "otherwise": "elements"
    }
  },
  "UISettings": {
    "theme": {
      "default": "dark"
    },
    "theme_id": {
      "default": "",
      "blank_from": {
        "theme": {
          "light": "light-modern",
          "dark": "dark-default"
        }
      },
      "otherwise": "dark"
    },
    "accent_color": {
      "default": ""
    },
    "font_family": {
      "default": ""
    },
    "lock_code": {
      "default": "",
      "max_length": 6,
      "digits": true
    },
    "idle_timeout_seconds": {
      "default": 0,
      "min": 0,
      "max": 86400,
      "integer": true
    },
    "idle_page": {
      "default": "main"
    },
    "page_transition": {
      "default": "none"
    },
    "page_transition_duration": {
      "default": 200,
      "min": 50,
      "max": 1000,
      "integer": true
    },
    "element_entry": {
      "default": "none"
    },
    "element_stagger_ms": {
      "default": 30,
      "min": 10,
      "max": 200,
      "integer": true
    },
    "element_stagger_style": {
      "default": "fade-up"
    },
    "show_error_messages": {
      "default": true
    },
    "auto_device_away": {
      "default": true
    },
    "auto_no_value": {
      "default": true
    },
    "auto_macro_running": {
      "default": "pulse",
      "words": [
        "pulse",
        "wheel",
        "progress",
        "off"
      ],
      "otherwise": "pulse"
    },
    "auto_command_refused": {
      "default": true
    },
    "auto_offline_cover": {
      "default": true
    },
    "auto_connection_tag": {
      "default": true
    },
    "auto_simulated_tag": {
      "default": true
    },
    "auto_touch_effects": {
      "default": true
    },
    "auto_notes": {
      "default": true
    }
  }
};

export const PAGE_RULES = {
  "page_types": [
    "page",
    "overlay",
    "sidebar",
    "subpage"
  ],
  "opens_over": [
    "overlay",
    "sidebar"
  ],
  "shown_in_container": [
    "subpage"
  ],
  "subpage_container": "subpage_container",
  "unknown_type_reads_as": "page",
  "every_page": "*",
  "navigation_words": {
    "back": "$back",
    "dismiss": "$dismiss"
  },
  "navigation_prefix": "$",
  "overlay_box": {
    "overlay": {
      "width": 31.25,
      "height": 37.5
    },
    "sidebar": {
      "width": 25
    }
  },
  "sidebar_height": 100
};

export const COLOR_PICKER = {
  "default_swatches": [
    "#ff0000",
    "#ff8000",
    "#ffd000",
    "#00ff00",
    "#00ffff",
    "#0000ff",
    "#c000ff",
    "#ffffff"
  ],
  "most_swatches": 16,
  "wide_from": 1.5,
  "one_line_of": 4,
  "padding_width_px": 24.0,
  "padding_height_px": 16.0,
  "gap_px": 8.0,
  "header_height_px": 34.0,
  "header_width_px": 62.0,
  "area_px": 160.0,
  "bar_px": 44.0,
  "swatch_px": 44.0
};
