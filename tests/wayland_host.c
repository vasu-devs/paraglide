// A test-only wlroots 0.20 host for one nested compositor. Hyprland needs
// xdg_wm_base v6 and a render node. No displays or input devices are opened.
#define WLR_USE_UNSTABLE
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <wayland-server-core.h>
#include <wlr/backend/headless.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_data_device.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_subcompositor.h>
#include <wlr/types/wlr_viewporter.h>
#include <wlr/types/wlr_xdg_decoration_v1.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/log.h>

static struct wlr_output *monitor;
static struct wlr_xdg_toplevel *window;
static struct wl_listener created, committed, destroyed;
static struct wl_event_source *tick;

static void commit(struct wl_listener *listener, void *data) {
    if (window && window->base->initial_commit) {
        wlr_xdg_toplevel_set_size(window, 1280, 800);
        wlr_xdg_toplevel_set_activated(window, true);
        wlr_xdg_toplevel_set_maximized(window, true);
        wlr_surface_send_enter(window->base->surface, monitor);
    }
}

static int frame(void *data) {
    // Release frame callbacks without scanning the surface out to a monitor.
    if (window && window->base->surface->mapped) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        wlr_surface_send_frame_done(window->base->surface, &now);
    }
    wl_event_source_timer_update(tick, 25);
    return 0;
}

static void unbind_window(struct wl_listener *listener, void *data) {
    window = NULL;
    wl_list_remove(&committed.link);
    wl_list_remove(&destroyed.link);
}

static void bind_window(struct wl_listener *listener, void *data) {
    if (window) {
        fprintf(stderr, "The test host accepts one surface only.\n");
        exit(1);
    }
    window = data;
    committed.notify = commit;
    destroyed.notify = unbind_window;
    wl_signal_add(&window->base->surface->events.commit, &committed);
    wl_signal_add(&window->events.destroy, &destroyed);
}

int main(void) {
    if (getenv("DISPLAY") || getenv("WAYLAND_DISPLAY") ||
        !access("/dev/input", F_OK) || !access("/run/user", F_OK) ||
        access("/run/paraglide-test", F_OK)) {
        return 1;
    }
    wlr_log_init(WLR_ERROR, NULL);
    struct wl_display *server = wl_display_create();
    if (!server) return 1;
    struct wl_event_loop *loop = wl_display_get_event_loop(server);
    struct wlr_backend *backend = wlr_headless_backend_create(loop);
    if (!backend) return 1;
    struct wlr_renderer *renderer = wlr_renderer_autocreate(backend);
    if (!renderer || wlr_renderer_get_drm_fd(renderer) < 0 ||
        !wlr_renderer_init_wl_display(renderer, server) ||
        !wlr_compositor_create(server, 6, renderer) ||
        !wlr_subcompositor_create(server) ||
        !wlr_viewporter_create(server) ||
        !wlr_data_device_manager_create(server)) return 1;
    struct wlr_seat *seat = wlr_seat_create(server, "empty");
    if (!seat) return 1;
    wlr_seat_set_capabilities(seat, 0);
    struct wlr_xdg_shell *shell = wlr_xdg_shell_create(server, 6);
    if (!shell || !wlr_xdg_decoration_manager_v1_create(server)) return 1;
    created.notify = bind_window;
    wl_signal_add(&shell->events.new_toplevel, &created);
    monitor = wlr_headless_add_output(backend, 1280, 800);
    if (!monitor || !wlr_backend_start(backend)) return 1;
    wlr_output_create_global(monitor, server);
    tick = wl_event_loop_add_timer(loop, frame, NULL);
    if (!tick || wl_event_source_timer_update(tick, 25) < 0 ||
        !wl_display_add_socket_auto(server)) return 1;
    wl_display_run(server);
    return 0;
}
