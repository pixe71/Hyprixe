"""Hyprixe launcher and display confirmation support for the pinned Rofi 2.0.0 build.

Stock drun interprets custom actions as mode switches. Reserve three otherwise
unused actions only when our application launcher explicitly opts in. Other
Rofi invocations keep upstream behaviour, including dmenu's return codes.
The preview cover property sizes and centers the image independently of launcher actions.
"""

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / "scripts"))
from source_layout import ROOT as REPOSITORY_ROOT, source_path, configure_imports, shell_bytes
configure_imports()
import argparse
from pathlib import Path
import sys

MARKER = '-hyprixe-launcher'
COVER_MARKER = 'hyprixe-preview-cover-centered'
COUNTDOWN_MARKER = '-hyprixe-display-countdown'
COUNTDOWN_LOCALE_MARKER = '-hyprixe-display-labels'
ORIGINAL = 'ModeMode retv = mode_result(sw, mretv, &input, selected_line);'
REPLACEMENT = '''ModeMode retv;
    unsigned int hyprixe_action = mretv & MENU_LOWER_MASK;
    if (find_arg("-hyprixe-launcher") >= 0 &&
        (mretv & MENU_CUSTOM_COMMAND) &&
        hyprixe_action >= 16 && hyprixe_action <= 18) {
      /* Return to the caller after closing the view; never execute shell text. */
      rofi_set_return_code(10 + hyprixe_action - 16);
      retv = MODE_EXIT;
    } else {
      retv = mode_result(sw, mretv, &input, selected_line);
    }'''
HOVER_ORIGINAL = 'RofiCursorType cursor_type = rofi_view_resolve_cursor(state, x, y);'
HOVER_REPLACEMENT = '''/* Hyprixe custom buttons have no hover state in stock Rofi 2.0.0. */
  if (find_arg("-hyprixe-launcher") >= 0) {
    widget *target = widget_find_mouse_target(
        WIDGET(state->main_window), WIDGET_TYPE_EDITBOX, x, y);
    if (target && rofi_theme_get_string(target, "action", NULL) == NULL) {
      target = NULL;
    }
    if (target != state->hyprixe_hover) {
      if (state->hyprixe_hover) {
        widget_set_state(state->hyprixe_hover, NULL);
      }
      state->hyprixe_hover = target;
      if (target) {
        widget_set_state(target, "hover");
      }
      rofi_view_queue_redraw();
    }
  }
  RofiCursorType cursor_type = rofi_view_resolve_cursor(state, x, y);'''
ENTER_ORIGINAL = '  wayland_cursor_update_for_seat(self);\n}'
ENTER_REPLACEMENT = '''  wayland_cursor_update_for_seat(self);
  if (find_arg("-hyprixe-launcher") >= 0) {
    RofiViewState *state = rofi_view_get_active();
    if (state) {
      self->button.x = wl_fixed_to_int(x);
      self->button.y = wl_fixed_to_int(y);
      self->motion.x = self->button.x;
      self->motion.y = self->button.y;
      rofi_view_handle_mouse_motion(state, self->button.x, self->button.y, FALSE);
    }
  }
}'''
LEAVE_ORIGINAL = '''    wayland->cursor.frame_cb = NULL;
  }
}

static void wayland_pointer_motion'''
LEAVE_REPLACEMENT = '''    wayland->cursor.frame_cb = NULL;
  }
  if (find_arg("-hyprixe-launcher") >= 0) {
    RofiViewState *state = rofi_view_get_active();
    if (state) {
      rofi_view_handle_mouse_motion(state, -1, -1, FALSE);
    }
    self->motion.x = -1;
    self->motion.y = -1;
  }
}

static void wayland_pointer_motion'''
COVER_ORIGINAL = '''cairo_surface_t *img = rofi_icon_fetcher_get(p->value.image.surface_id);

      if (img != NULL) {
        cairo_pattern_t *pat = cairo_pattern_create_for_surface(img);
        cairo_surface_set_device_scale(img, scale, scale);
        cairo_pattern_set_extend(pat, CAIRO_EXTEND_REPEAT);'''
COVER_REPLACEMENT = '''cairo_surface_t *img = rofi_icon_fetcher_get(p->value.image.surface_id);

      const gboolean cover = p->value.image.scaling == ROFI_SCALE_HEIGHT &&
          wid->w > 0 && wid->h > 0 &&
          rofi_theme_get_boolean(wid, "hyprixe-preview-cover", FALSE);
      /* Decode at height first. Request width for a taller source image. */
      if (img != NULL && cover && cairo_image_surface_get_width(img) < wid->w * (int)scale) {
        img = rofi_icon_fetcher_get(rofi_icon_fetcher_query_advanced(
            p->value.image.url, wid->w, -1));
      }

      if (img != NULL) {
        cairo_surface_set_device_scale(img, scale, scale);
        cairo_pattern_t *pat = cairo_pattern_create_for_surface(img);
        if (cover) {
          const double width = cairo_image_surface_get_width(img) / (double)scale;
          const double height = cairo_image_surface_get_height(img) / (double)scale;
          const double inverse = MIN(width / wid->w, height / wid->h);
          cairo_matrix_t matrix;
          /* A pattern matrix maps widget coordinates back to the source. */
          cairo_matrix_init(&matrix, inverse, 0, 0, inverse,
              (width - wid->w * inverse) / 2.0,
              (height - wid->h * inverse) / 2.0);
          cairo_pattern_set_matrix(pat, &matrix);
          cairo_pattern_set_extend(pat, CAIRO_EXTEND_PAD);
          g_debug("hyprixe-preview-cover-centered: %dx%d", wid->w, wid->h);
        } else {
          cairo_pattern_set_extend(pat, CAIRO_EXTEND_REPEAT);
        }'''
COUNTDOWN_WIDGETS = '''typedef struct {
  widget widget;
  double remaining_fraction;
} HyprixeCountdownBar;

static void hyprixe_countdown_bar_draw(widget *wid, cairo_t *draw) {
  HyprixeCountdownBar *bar = (HyprixeCountdownBar *)wid;
  rofi_theme_get_color(wid, "foreground-color", draw);
  const int left = widget_padding_get_left(wid);
  const int top = widget_padding_get_top(wid);
  cairo_rectangle(draw, left, top,
                  (wid->w - widget_padding_get_padding_width(wid)) *
                      bar->remaining_fraction,
                  wid->h - widget_padding_get_padding_height(wid));
  cairo_fill(draw);
}

static int hyprixe_countdown_bar_height(widget *wid,
                                       G_GNUC_UNUSED const int width) {
  return distance_get_pixel(rofi_theme_get_distance(wid, "height", 4),
                            ROFI_ORIENTATION_VERTICAL) +
         widget_padding_get_padding_height(wid);
}

static void hyprixe_countdown_bar_free(widget *wid) { g_free(wid); }

static gboolean hyprixe_countdown_update(RofiViewState *state) {
  const gint64 duration = state->hyprixe_countdown_deadline -
                          state->hyprixe_countdown_start;
  const gint64 remaining = CLAMP(state->hyprixe_countdown_deadline -
                                     g_get_monotonic_time(), 0, duration);
  const gint64 seconds = remaining / G_USEC_PER_SEC +
                         (remaining % G_USEC_PER_SEC != 0);
  if (seconds != state->hyprixe_countdown_seconds) {
    char *message = mode_get_message(state->sw);
    char *argument = NULL;
    char **labels = NULL;
    if (find_arg_str("-hyprixe-display-labels", &argument) >= 0 && argument)
      labels = g_strsplit(argument, "\\037", -1);
    char *label;
    if (labels && seconds < g_strv_length(labels))
      label = g_strdup_printf("%s\\n%s", message ? message : "", labels[seconds]);
    else
      label = g_strdup_printf("%s  %2" G_GINT64_FORMAT " s", message ? message : "", seconds);
    textbox_text(state->mesg_tb, label);
    g_free(label);
    g_free(message);
    g_strfreev(labels);
    state->hyprixe_countdown_seconds = seconds;
  }
  HyprixeCountdownBar *bar = (HyprixeCountdownBar *)state->hyprixe_countdown_bar;
  bar->remaining_fraction = (double)remaining / duration;
  widget_queue_redraw(WIDGET(bar));
  return remaining > 0;
}

static gboolean hyprixe_countdown_tick(gpointer data) {
  RofiViewState *state = data;
  gboolean running = hyprixe_countdown_update(state);
  rofi_view_queue_redraw();
  if (!running)
    state->hyprixe_countdown_timer = 0;
  return running;
}

static void hyprixe_countdown_add(RofiViewState *state, widget *parent) {
  char *argument = NULL;
  char *end = NULL;
  if (find_arg("-dmenu") < 0 ||
      find_arg_str("-hyprixe-display-countdown", &argument) < 0 || !argument)
    return;
  const gint64 start = g_ascii_strtoll(argument, &end, 10);
  if (start <= 0 || *end != ':')
    return;
  const gint64 deadline = g_ascii_strtoll(end + 1, &end, 10);
  if (deadline <= start || *end != '\\0')
    return;

  HyprixeCountdownBar *bar = g_new0(HyprixeCountdownBar, 1);
  widget_init(WIDGET(bar), parent, WIDGET_TYPE_UNKNOWN, "hyprixe-countdown-bar");
  bar->widget.draw = hyprixe_countdown_bar_draw;
  bar->widget.free = hyprixe_countdown_bar_free;
  bar->widget.get_desired_height = hyprixe_countdown_bar_height;
  box_add((box *)parent, WIDGET(bar), FALSE);
  state->hyprixe_countdown_bar = WIDGET(bar);
  state->hyprixe_countdown_start = start;
  state->hyprixe_countdown_deadline = deadline;
  state->hyprixe_countdown_seconds = -1;
  if (hyprixe_countdown_update(state))
    state->hyprixe_countdown_timer = g_timeout_add(40, hyprixe_countdown_tick, state);
}

'''
PATCHES = (
    ('source/rofi.c', ORIGINAL, REPLACEMENT),
    ('include/view-internal.h', 'box *main_window;', 'box *main_window;\n  widget *hyprixe_hover;'),
    ('source/view.c', HOVER_ORIGINAL, HOVER_REPLACEMENT),
    ('source/wayland/display.c', '#include "settings.h"', '#include "settings.h"\n#include "helper.h"'),
    ('source/wayland/display.c', ENTER_ORIGINAL, ENTER_REPLACEMENT),
    ('source/wayland/display.c', LEAVE_ORIGINAL, LEAVE_REPLACEMENT),
    ('source/theme.c', COVER_ORIGINAL, COVER_REPLACEMENT),
    ('include/view-internal.h', 'textbox *mesg_tb;', '''textbox *mesg_tb;
  widget *hyprixe_countdown_bar;
  gint64 hyprixe_countdown_start, hyprixe_countdown_deadline, hyprixe_countdown_seconds;
  guint hyprixe_countdown_timer;'''),
    ('source/view.c', 'void rofi_view_free(RofiViewState *state) {',
     '''void rofi_view_free(RofiViewState *state) {
  if (state->hyprixe_countdown_timer)
    g_source_remove(state->hyprixe_countdown_timer);'''),
    ('source/view.c', 'static void rofi_view_add_widget(RofiViewState *state,',
     COUNTDOWN_WIDGETS + 'static void rofi_view_add_widget(RofiViewState *state,'),
    ('source/view.c', 'box_add((box *)parent_widget, WIDGET(state->mesg_box), FALSE);',
     '''box_add((box *)parent_widget, WIDGET(state->mesg_box), FALSE);
    hyprixe_countdown_add(state, parent_widget);'''),
)


def patch_source(source):
    changes = {}
    for name, original, replacement in PATCHES:
        path = Path(source) / name
        text = changes.get(path, None)
        if text is None:
            text = path.read_text()
        if replacement in text:
            continue
        if (name == 'source/rofi.c' and MARKER in text) or text.count(original) != 1:
            raise ValueError(f'Unsupported Rofi source: expected the pinned 2.0.0 content in {name}')
        changes[path] = text.replace(original, replacement)
    for path, text in changes.items():
        path.write_text(text)


def has_launcher_actions(executable):
    if not executable:
        return False
    try:
        return MARKER.encode() in Path(executable).read_bytes()
    except OSError:
        return False


def has_launcher_cover(executable):
    """Require centered cover, including when an older Hyprixe build is installed."""
    if not executable:
        return False
    try:
        return COVER_MARKER.encode() in Path(executable).read_bytes()
    except OSError:
        return False


def has_display_countdown(executable):
    if not executable:
        return False
    try:
        binary = Path(executable).read_bytes()
        return all(marker.encode() in binary for marker in (COUNTDOWN_MARKER, COUNTDOWN_LOCALE_MARKER))
    except OSError:
        return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--patch', required=True, type=Path)
    args = parser.parse_args()
    try:
        patch_source(args.patch)
    except (OSError, ValueError) as exc:
        print(f'ERROR: Rofi launcher preparation: {exc}', file=sys.stderr)
        sys.exit(1)
