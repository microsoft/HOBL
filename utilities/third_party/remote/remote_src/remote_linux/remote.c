#include <rfb/rfb.h>
#include <xcb/xcb.h>
#include <xcb/xtest.h>
#include <xcb/xcb_keysyms.h>
#include <gio/gio.h>
#include <gio/gunixfdlist.h>
#include <pipewire/pipewire.h>
#include <spa/param/buffers.h>
#include <spa/param/video/format-utils.h>
#include <spa/pod/builder.h>
#include <spa/utils/result.h>
#include <X11/keysym.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input-event-codes.h>
#include <pthread.h>
#include <signal.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void dirty_copy(const uint8_t* data, int width, int height, int nbytes);
static void convert_bgrx_to_rgb(const uint8_t* in, uint16_t width, uint16_t height, uint8_t* buff);
static void x11_get_window_size(xcb_connection_t* conn, xcb_window_t window, uint16_t* width, uint16_t* height);
static void x11_get_window_image(xcb_connection_t* conn, xcb_window_t window, uint8_t* buff);
static void x11_send_keycode(xcb_connection_t *conn, xcb_keycode_t keycode, int press);
static void x11_send_keysym(xcb_connection_t *conn, xcb_keysym_t keysym, int press);
static void x11_send_button(xcb_connection_t *conn, xcb_button_t button, int press);
static void x11_send_motion(xcb_connection_t *conn, int16_t x, int16_t y);
static void x11_release_ctrl_c(xcb_connection_t *conn);

xcb_connection_t* conn;

#define MAX_WAIT_TIME_SEC 120

#define PORTAL_BUS        "org.freedesktop.portal.Desktop"
#define PORTAL_PATH       "/org/freedesktop/portal/desktop"
#define REMOTE_DESKTOP    "org.freedesktop.portal.RemoteDesktop"
#define SCREEN_CAST       "org.freedesktop.portal.ScreenCast"
#define CLIPBOARD         "org.freedesktop.portal.Clipboard"
#define DISPLAY_CONFIG    "org.gnome.Mutter.DisplayConfig"
#define DISPLAY_PATH      "/org/gnome/Mutter/DisplayConfig"
#define PORTAL_TOKEN_FILE ".remote-portal-restore-token"

#define BUTTON_MASK_LEFT   rfbButton1Mask
#define BUTTON_MASK_MIDDLE rfbButton2Mask
#define BUTTON_MASK_RIGHT  rfbButton3Mask
#define BUTTON_MASK_UP     rfbWheelUpMask
#define BUTTON_MASK_DOWN   rfbWheelDownMask

#define X11_BUTTON_LEFT   XCB_BUTTON_INDEX_1
#define X11_BUTTON_MIDDLE XCB_BUTTON_INDEX_2
#define X11_BUTTON_RIGHT  XCB_BUTTON_INDEX_3
#define X11_BUTTON_UP     XCB_BUTTON_INDEX_4
#define X11_BUTTON_DOWN   XCB_BUTTON_INDEX_5

static struct {
    GDBusConnection* bus;
    GFile* token_file;
    char* session;
    guint32 stream;
    gint32 logical_width;
    gint32 logical_height;
    gboolean relative_pointer_motion;
    double pointer_x;
    double pointer_y;
    gboolean pointer_initialized;
    struct pw_main_loop* loop;
    struct pw_context* context;
    struct pw_core* core;
    struct pw_stream* capture;
    struct spa_hook core_listener;
    struct spa_hook stream_listener;
    struct spa_video_info_raw format;
    uint8_t* pixels;
    gboolean frame_ready;
    int fd;
    int buttons;
    gboolean stopped;
    gboolean failed;
    guint closed_subscription;
} wayland = { .fd = -1 };

typedef struct {
    GMainLoop* loop;
    const char* handle;
    GVariant* result;
    gboolean received;
} PortalRequest;

rfbScreenInfoPtr rfbScreen;

rfbBool clientConnected = FALSE;

typedef struct {
    int fd;
    guint32 serial;
    GBytes* text;
    gsize offset;
} ClipboardWrite;

static struct {
    gboolean enabled;
    gboolean requested;
    GMainContext* context;
    GThread* thread;
    gint stopping;
    guint owner_subscription;
    guint transfer_subscription;
    GMutex mutex;
    GBytes* pending;
    GBytes* owned;
    int read_fd;
    GByteArray* incoming;
    GList* writes;
} clipboard = { .read_fd = -1 };

static GVariant* clipboard_call(const char* method, GVariant* parameters,
                                gboolean needs_fd, int* fd)
{
    GError* error    = NULL;
    GUnixFDList* fds = NULL;

    GVariant* reply = g_dbus_connection_call_with_unix_fd_list_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH, CLIPBOARD, method, parameters,
        needs_fd ? G_VARIANT_TYPE("(h)") : G_VARIANT_TYPE_UNIT,
        G_DBUS_CALL_FLAGS_NONE, 5000, NULL, &fds, NULL, &error);

    if (reply && needs_fd) {
        gint32 index;
        g_variant_get(reply, "(h)", &index);

        *fd = fds ? g_unix_fd_list_get(fds, index, &error) : -1;

        if (*fd < 0) {
            rfbErr("Wayland clipboard %s returned no usable descriptor: %s\n",
                   method, error ? error->message : "missing descriptor list");
            g_clear_pointer(&reply, g_variant_unref);
        }
    }

    if (!reply && error)
        rfbErr("Wayland clipboard %s failed: %s\n", method, error->message);

    g_clear_error(&error);
    g_clear_object(&fds);
    return reply;
}

static gboolean clipboard_nonblocking(int fd)
{
    int flags = fcntl(fd, F_GETFL);

    if (flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) >= 0)
        return TRUE;

    rfbErr("Cannot make Wayland clipboard descriptor nonblocking: %s\n", strerror(errno));
    return FALSE;
}

static void clipboard_cancel_read(void)
{
    if (clipboard.read_fd >= 0)
        close(clipboard.read_fd);

    clipboard.read_fd = -1;
    g_clear_pointer(&clipboard.incoming, g_byte_array_unref);
}

static void clipboard_write_done(guint32 serial, gboolean success)
{
    GVariant* reply = clipboard_call("SelectionWriteDone",
        g_variant_new("(oub)", wayland.session, serial, success), FALSE, NULL);

    if (reply)
        g_variant_unref(reply);
}

static void clipboard_owner_changed(GDBusConnection* bus, const char* sender,
                                    const char* path, const char* interface,
                                    const char* signal, GVariant* parameters, gpointer data)
{
    (void)bus; (void)sender; (void)path; (void)interface; (void)signal; (void)data;

    const char* session;
    GVariant* options;

    g_variant_get(parameters, "(&o@a{sv})", &session, &options);

    if (!clipboard.enabled || strcmp(session, wayland.session) != 0) {
        g_variant_unref(options);
        return;
    }

    clipboard_cancel_read();
    gboolean session_owner = FALSE;
    g_variant_lookup(options, "session_is_owner", "b", &session_owner);

    if (session_owner) {
        g_variant_unref(options);
        return;
    }

    g_clear_pointer(&clipboard.owned, g_bytes_unref);

    GVariant* types = g_variant_lookup_value(options, "mime_types", NULL);

    if (types && g_variant_is_of_type(types, G_VARIANT_TYPE("(as)"))) {
        GVariant* array = g_variant_get_child_value(types, 0);
        g_variant_unref(types);
        types = array;
    }

    if (types && !g_variant_is_of_type(types, G_VARIANT_TYPE_STRING_ARRAY)) {
        rfbErr("Unsupported clipboard mime_types variant type: %s\n",
            g_variant_get_type_string(types));
        g_clear_pointer(&types, g_variant_unref);
    }

    const char* mime = NULL;

    if (types) {
        GVariantIter iter;
        const char* type;

        g_variant_iter_init(&iter, types);

        while (g_variant_iter_next(&iter, "&s", &type)) {
            if (strcmp(type, "text/plain;charset=utf-8") == 0) {
                mime = type;
                break;
            }

            if (strcmp(type, "text/plain") == 0)
                mime = type;
        }
    }

    if (mime) {
        GVariant* reply = clipboard_call("SelectionRead",
            g_variant_new("(os)", wayland.session, mime), TRUE, &clipboard.read_fd);

        if (reply) {
            g_variant_unref(reply);

            if (clipboard_nonblocking(clipboard.read_fd))
                clipboard.incoming = g_byte_array_new();
            else
                clipboard_cancel_read();
        }
    } else if (rfbScreen) {
        rfbSendServerCutTextUTF8(rfbScreen, "", 0, NULL, 0);
    }

    if (types)
        g_variant_unref(types);

    g_variant_unref(options);
}

static void clipboard_transfer(GDBusConnection* bus, const char* sender,
                               const char* path, const char* interface,
                               const char* signal, GVariant* parameters, gpointer data)
{
    (void)bus; (void)sender; (void)path; (void)interface; (void)signal; (void)data;

    const char* session;
    const char* mime;
    guint32 serial;

    g_variant_get(parameters, "(&o&su)", &session, &mime, &serial);

    if (!clipboard.enabled || strcmp(session, wayland.session) != 0)
        return;

    if (!clipboard.owned ||
        (strcmp(mime, "text/plain;charset=utf-8") != 0 && strcmp(mime, "text/plain") != 0)) {
        rfbErr("Cannot supply requested Wayland clipboard MIME type: %s\n", mime);
        clipboard_write_done(serial, FALSE);
        return;
    }

    int fd = -1;

    GVariant* reply = clipboard_call("SelectionWrite",
        g_variant_new("(ou)", wayland.session, serial), TRUE, &fd);

    if (!reply) {
        clipboard_write_done(serial, FALSE);
        return;
    }

    g_variant_unref(reply);

    if (!clipboard_nonblocking(fd)) {
        close(fd);
        clipboard_write_done(serial, FALSE);
        return;
    }

    ClipboardWrite* transfer = g_new0(ClipboardWrite, 1);
    transfer->fd             = fd;
    transfer->serial         = serial;
    transfer->text           = g_bytes_ref(clipboard.owned);

    clipboard.writes = g_list_prepend(clipboard.writes, transfer);
}

static void clipboard_init(void)
{
    GVariant* reply = clipboard_call("RequestClipboard",
        g_variant_new("(oa{sv})", wayland.session, NULL), FALSE, NULL);

    if (!reply) {
        rfbLog("Wayland clipboard unavailable; continuing without clipboard support\n");
        return;
    }

    g_variant_unref(reply);

    clipboard.requested = TRUE;
    clipboard.context   = g_main_context_new();

    g_main_context_push_thread_default(clipboard.context);

    clipboard.owner_subscription = g_dbus_connection_signal_subscribe(
        wayland.bus, PORTAL_BUS, CLIPBOARD, "SelectionOwnerChanged",
        PORTAL_PATH, NULL, G_DBUS_SIGNAL_FLAGS_NONE,
        clipboard_owner_changed, NULL, NULL);

    clipboard.transfer_subscription = g_dbus_connection_signal_subscribe(
        wayland.bus, PORTAL_BUS, CLIPBOARD, "SelectionTransfer",
        PORTAL_PATH, NULL, G_DBUS_SIGNAL_FLAGS_NONE,
        clipboard_transfer, NULL, NULL);

    g_main_context_pop_thread_default(clipboard.context);
}

static void handleClientXCutText(char* text, int len, rfbClientPtr client)
{
    (void)client;

    if (!clipboard.enabled)
        return;

    if (len < 0 || (len > 0 && !text)) {
        return;
    }

    if (len > 0 && text[len - 1] == '\0')
        len--;

    if (len > 0 && !g_utf8_validate(text, len, NULL)) {
        rfbErr("Client clipboard is not valid UTF-8\n");
        return;
    }

    GBytes* value = g_bytes_new(len ? text : "", (gsize)len);

    g_mutex_lock(&clipboard.mutex);
    g_clear_pointer(&clipboard.pending, g_bytes_unref);
    clipboard.pending = value;
    g_mutex_unlock(&clipboard.mutex);
}

static void clipboard_process(void)
{
    if (!clipboard.enabled || g_atomic_int_get(&clipboard.stopping))
        return;

    g_mutex_lock(&clipboard.mutex);
    GBytes* pending   = clipboard.pending;
    clipboard.pending = NULL;
    g_mutex_unlock(&clipboard.mutex);

    if (pending) {
        const char* types[] = { "text/plain;charset=utf-8", "text/plain", NULL };
        GVariantBuilder options;

        g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&options, "{sv}", "mime_types", g_variant_new_strv(types, -1));

        GVariant* reply = clipboard_call("SetSelection",
            g_variant_new("(oa{sv})", wayland.session, &options), FALSE, NULL);

        if (reply) {
            g_variant_unref(reply);
            clipboard_cancel_read();
            g_clear_pointer(&clipboard.owned, g_bytes_unref);

            clipboard.owned = pending;
        } else
            g_bytes_unref(pending);
    }

    if (clipboard.read_fd >= 0) {
        guint8 buffer[65536];
        ssize_t count = read(clipboard.read_fd, buffer, sizeof(buffer));

        if (count > 0) {
            if ((gsize)count > (gsize)INT_MAX - clipboard.incoming->len) {
                rfbErr("Wayland clipboard exceeds the RFB text length limit\n");
                clipboard_cancel_read();
            } else
                g_byte_array_append(clipboard.incoming, buffer, (guint)count);
        } else if (count == 0) {
            if (!clipboard.incoming->len ||
                g_utf8_validate((const char*)clipboard.incoming->data,
                                clipboard.incoming->len, NULL)) {
                rfbSendServerCutTextUTF8(rfbScreen,
                    clipboard.incoming->len ? (char*)clipboard.incoming->data : "",
                    (int)clipboard.incoming->len, NULL, 0);
            } else
                rfbErr("Wayland clipboard is not valid UTF-8\n");
            clipboard_cancel_read();
        } else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
            rfbErr("Cannot read Wayland clipboard: %s\n", strerror(errno));
            clipboard_cancel_read();
        }
    }

    if (!clipboard.writes)
        return;

    /* A clipboard consumer may close its pipe early. Block SIGPIPE only here */
    sigset_t blocked, previous, pending_signals;
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGPIPE);
    int error = pthread_sigmask(SIG_BLOCK, &blocked, &previous);

    if (error) {
        rfbErr("Cannot block clipboard SIGPIPE: %s\n", strerror(error));
        return;
    }

    sigpending(&pending_signals);
    gboolean had_sigpipe = sigismember(&pending_signals, SIGPIPE) == 1;

    GList* item = clipboard.writes;

    while (item) {
        GList* next              = item->next;
        ClipboardWrite* transfer = item->data;

        gsize length;
        const guint8* text = g_bytes_get_data(transfer->text, &length);
        gboolean success   = TRUE;

        if (transfer->offset < length) {
            gsize remaining = length - transfer->offset;
            ssize_t count   = write(transfer->fd, text + transfer->offset,
                                    MIN(remaining, (gsize)65536));

            if (count > 0)
                transfer->offset += (gsize)count;
            else if (count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                rfbErr("Cannot write Wayland clipboard: %s\n", strerror(errno));
                success = FALSE;
            }
        }

        if (!success || transfer->offset == length) {
            close(transfer->fd);
            clipboard_write_done(transfer->serial, success);
            g_bytes_unref(transfer->text);
            g_free(transfer);

            clipboard.writes = g_list_delete_link(clipboard.writes, item);
        }

        item = next;
    }

    if (!had_sigpipe) {
        struct timespec timeout = { 0 };
        while (sigtimedwait(&blocked, NULL, &timeout) < 0 && errno == EINTR) {}
    }

    error = pthread_sigmask(SIG_SETMASK, &previous, NULL);

    if (error)
        rfbErr("Cannot restore clipboard signal mask: %s\n", strerror(error));
}

static gpointer clipboard_thread_main(gpointer data)
{
    (void)data;

    g_main_context_push_thread_default(clipboard.context);

    while (!g_atomic_int_get(&clipboard.stopping)) {
        while (!g_atomic_int_get(&clipboard.stopping) &&
               g_main_context_iteration(clipboard.context, FALSE)) {}

        if (g_atomic_int_get(&clipboard.stopping))
            break;

        clipboard_process();
        g_usleep(10 * 1000);
    }

    g_main_context_pop_thread_default(clipboard.context);
    return NULL;
}

static gboolean clipboard_start(void)
{
    if (!clipboard.enabled)
        return TRUE;

    g_atomic_int_set(&clipboard.stopping, FALSE);

    GError* error    = NULL;
    clipboard.thread = g_thread_try_new("clipboard", clipboard_thread_main, NULL, &error);

    if (!clipboard.thread) {
        rfbErr("Cannot start Wayland clipboard thread: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    return TRUE;
}

static void clipboard_stop(void)
{
    if (!clipboard.thread)
        return;

    g_atomic_int_set(&clipboard.stopping, TRUE);
    g_thread_join(clipboard.thread);
    clipboard.thread = NULL;
}

static void clipboard_cleanup(void)
{
    clipboard_stop();

    if (clipboard.owner_subscription)
        g_dbus_connection_signal_unsubscribe(wayland.bus, clipboard.owner_subscription);

    if (clipboard.transfer_subscription)
        g_dbus_connection_signal_unsubscribe(wayland.bus, clipboard.transfer_subscription);

    clipboard_cancel_read();

    for (GList* item = clipboard.writes; item; item = item->next) {
        ClipboardWrite* transfer = item->data;

        close(transfer->fd);
        g_bytes_unref(transfer->text);
        g_free(transfer);
    }

    g_clear_pointer(&clipboard.writes, g_list_free);
    g_clear_pointer(&clipboard.owned, g_bytes_unref);

    g_mutex_lock(&clipboard.mutex);
    g_clear_pointer(&clipboard.pending, g_bytes_unref);
    g_mutex_unlock(&clipboard.mutex);

    if (clipboard.context) {
        while (g_main_context_iteration(clipboard.context, FALSE)) {}
        g_clear_pointer(&clipboard.context, g_main_context_unref);
    }
}

static void portal_response(GDBusConnection* bus, const char* sender,
                            const char* path, const char* interface,
                            const char* signal, GVariant* parameters, gpointer data)
{
    (void)bus; (void)sender; (void)interface; (void)signal;

    PortalRequest* request = data;
    guint32 response;
    GVariant* result;

    if (g_strcmp0(path, request->handle) != 0)
        return;

    g_variant_get(parameters, "(u@a{sv})", &response, &result);
    request->received = TRUE;

    if (response == 0)
        request->result = result;
    else {
        rfbErr("Wayland portal request rejected (response %u)\n", response);
        g_variant_unref(result);
    }

    g_main_loop_quit(request->loop);
}

static gboolean portal_timeout(gpointer data)
{
    PortalRequest* request = data;
    rfbErr("Wayland portal request timed out\n");
    g_main_loop_quit(request->loop);
    return G_SOURCE_REMOVE;
}

static GVariant* portal_request(const char* interface, const char* method,
                                GVariantBuilder* options)
{
    GError* error         = NULL;
    PortalRequest request = { 0 };

    char* token = g_strdup_printf("remote_%" G_GINT64_FORMAT, g_get_monotonic_time());
    g_variant_builder_add(options, "{sv}", "handle_token", g_variant_new_string(token));
    g_free(token);

    GVariant* parameters;

    if (strcmp(method, "CreateSession") == 0)
        parameters = g_variant_new("(a{sv})", options);
    else if (strcmp(method, "Start") == 0)
        parameters = g_variant_new("(osa{sv})", wayland.session, "", options);
    else
        parameters = g_variant_new("(oa{sv})", wayland.session, options);

    request.loop = g_main_loop_new(NULL, FALSE);

    guint subscription = g_dbus_connection_signal_subscribe(
        wayland.bus, PORTAL_BUS, "org.freedesktop.portal.Request", "Response",
        NULL, NULL, G_DBUS_SIGNAL_FLAGS_NONE, portal_response, &request, NULL);

    GVariant* reply = g_dbus_connection_call_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH, interface, method, parameters,
        G_VARIANT_TYPE("(o)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

    if (reply) {
        g_variant_get(reply, "(&o)", &request.handle);
        guint timeout = g_timeout_add_seconds(300, portal_timeout, &request);
        g_main_loop_run(request.loop);

        if (request.received)
            g_source_remove(timeout);
        else {
            GVariant* closed = g_dbus_connection_call_sync(
                wayland.bus, PORTAL_BUS, request.handle,
                "org.freedesktop.portal.Request", "Close", NULL, NULL,
                G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

            if (closed)
                g_variant_unref(closed);
            else {
                rfbErr("Cannot close Wayland request: %s\n", error->message);
                g_clear_error(&error);
            }
        }

        g_variant_unref(reply);
    } else {
        rfbErr("Wayland %s failed: %s\n", method, error->message);
        g_clear_error(&error);
    }

    g_dbus_connection_signal_unsubscribe(wayland.bus, subscription);
    g_main_loop_unref(request.loop);
    return request.result;
}

static void portal_session_closed(GDBusConnection* bus, const char* sender,
                                  const char* path, const char* interface,
                                  const char* signal, GVariant* parameters, gpointer data)
{
    (void)bus; (void)sender; (void)path; (void)interface;
    (void)signal; (void)parameters; (void)data;

    rfbErr("Wayland sharing session closed\n");
    wayland.stopped = TRUE;
}

static gboolean portal_add_persistence(GVariantBuilder* options)
{
    GError* error   = NULL;
    GVariant* reply = g_dbus_connection_call_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH, "org.freedesktop.DBus.Properties",
        "Get", g_variant_new("(ss)", REMOTE_DESKTOP, "version"),
        G_VARIANT_TYPE("(v)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

    if (!reply) {
        rfbErr("Cannot query RemoteDesktop portal version: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    GVariant* version;
    g_variant_get(reply, "(v)", &version);

    gboolean valid = g_variant_is_of_type(version, G_VARIANT_TYPE_UINT32);
    guint32 number = valid ? g_variant_get_uint32(version) : 0;

    g_variant_unref(version);
    g_variant_unref(reply);

    if (!valid) {
        rfbErr("RemoteDesktop portal returned an invalid version\n");
        return FALSE;
    }

    if (number < 2) {
        rfbErr("RemoteDesktop portal does not support persistent permissions; "
               "authorization will be requested each launch\n");
        return TRUE;
    }

    wayland.token_file = g_file_new_for_path(PORTAL_TOKEN_FILE);

    char* token  = NULL;
    gsize length = 0;

    if (!g_file_load_contents(wayland.token_file, NULL, &token, &length, NULL, &error)) {
        if (!g_error_matches(error, G_IO_ERROR, G_IO_ERROR_NOT_FOUND)) {
            rfbErr("Cannot read %s: %s\n", PORTAL_TOKEN_FILE, error->message);
            g_clear_error(&error);
            return FALSE;
        }

        g_clear_error(&error);
    } else {
        if (!length || strlen(token) != length || !g_utf8_validate(token, length, NULL)) {
            rfbErr("Invalid restore token in %s; remove the file to authorize again\n",
                    PORTAL_TOKEN_FILE);
            g_free(token);
            return FALSE;
        }

        g_variant_builder_add(options, "{sv}", "restore_token", g_variant_new_string(token));
        g_free(token);
    }

    g_variant_builder_add(options, "{sv}", "persist_mode", g_variant_new_uint32(2));
    return TRUE;
}

static gboolean portal_save_token(GVariant* result)
{
    if (!wayland.token_file)
        return TRUE;

    GError* error     = NULL;
    const char* token = NULL;

    if (g_variant_lookup(result, "restore_token", "&s", &token) && *token) {
        /* Restore tokens are single-use: atomically replace with the new one. */
        if (!g_file_replace_contents(wayland.token_file, token, strlen(token), NULL, FALSE,
                                    G_FILE_CREATE_PRIVATE | G_FILE_CREATE_REPLACE_DESTINATION,
                                    NULL, NULL, &error)) {
            rfbErr("Cannot save %s: %s\n", PORTAL_TOKEN_FILE, error->message);
            g_clear_error(&error);
            return FALSE;
        }
    } else {
        rfbErr("Portal did not grant persistent permissions; "
               "authorization may be requested next launch\n");

        if (!g_file_delete(wayland.token_file, NULL, &error) &&
            !g_error_matches(error, G_IO_ERROR, G_IO_ERROR_NOT_FOUND)) {
            rfbErr("Cannot remove stale %s: %s\n", PORTAL_TOKEN_FILE, error->message);
            g_clear_error(&error);
            return FALSE;
        }

        g_clear_error(&error);
    }

    return TRUE;
}

static void wayland_cleanup(void)
{
    clipboard_cleanup();

    if (wayland.capture) {
        spa_hook_remove(&wayland.stream_listener);
        pw_stream_destroy(wayland.capture);
    }

    if (wayland.core) {
        spa_hook_remove(&wayland.core_listener);
        pw_core_disconnect(wayland.core);
    }

    if (wayland.context)
        pw_context_destroy(wayland.context);

    if (wayland.loop) {
        pw_loop_leave(pw_main_loop_get_loop(wayland.loop));
        pw_main_loop_destroy(wayland.loop);
    }

    free(wayland.pixels);

    if (wayland.fd >= 0)
        close(wayland.fd);

    if (wayland.closed_subscription)
        g_dbus_connection_signal_unsubscribe(wayland.bus, wayland.closed_subscription);

    if (wayland.session) {
        GError* error   = NULL;
        GVariant* reply = g_dbus_connection_call_sync(
            wayland.bus, PORTAL_BUS, wayland.session,
            "org.freedesktop.portal.Session", "Close", NULL, NULL,
            G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

        if (reply)
            g_variant_unref(reply);
        else {
            rfbErr("Cannot close Wayland session: %s\n", error->message);
            g_clear_error(&error);
        }

        g_free(wayland.session);
    }

    if (wayland.bus)
        g_object_unref(wayland.bus);

    g_clear_object(&wayland.token_file);
}

static void capture_error(const char* message)
{
    rfbErr("Wayland capture failed: %s\n", message);
    wayland.failed  = TRUE;
    wayland.stopped = TRUE;
}

static void capture_core_error(void* data, uint32_t id, int seq,
                               int res, const char* message)
{
    (void)data; (void)id; (void)seq; (void)res;
    capture_error(message);
}

static void capture_state_changed(void* data, enum pw_stream_state old,
                                  enum pw_stream_state state, const char* error)
{
    (void)data; (void)old;

    if (state == PW_STREAM_STATE_ERROR)
        capture_error(error ? error : "PipeWire stream error");
    else if (state == PW_STREAM_STATE_UNCONNECTED)
        capture_error("PipeWire stream disconnected");
}

static void capture_format_changed(void* data, uint32_t id, const struct spa_pod* param)
{
    (void)data;

    struct spa_video_info_raw format = { 0 };

    if (id != SPA_PARAM_Format || !param)
        return;

    if (spa_format_video_raw_parse(param, &format) < 0 ||
        (format.format != SPA_VIDEO_FORMAT_RGBx && format.format != SPA_VIDEO_FORMAT_RGBA &&
         format.format != SPA_VIDEO_FORMAT_BGRx && format.format != SPA_VIDEO_FORMAT_BGRA) ||
        !format.size.width || !format.size.height ||
        format.size.width > UINT16_MAX || format.size.height > UINT16_MAX ||
        (uint64_t)format.size.width * format.size.height * 4 > INT_MAX) {
        capture_error("unsupported pixel format or dimensions");
        return;
    }

    if (wayland.pixels && (format.size.width != wayland.format.size.width ||
                           format.size.height != wayland.format.size.height)) {
        capture_error("resolution changed; restart capture");
        return;
    }

    if (!wayland.pixels) {
        wayland.pixels = malloc((size_t)format.size.width * format.size.height * 4);

        if (!wayland.pixels) {
            capture_error("cannot allocate pixel buffer");
            return;
        }
    }

    wayland.format = format;

    uint8_t storage[256];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(storage, sizeof(storage));
    const struct spa_pod* buffers  = spa_pod_builder_add_object(
        &builder, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers,
        SPA_PARAM_BUFFERS_dataType,
        SPA_POD_CHOICE_FLAGS_Int((1u << SPA_DATA_MemPtr) | (1u << SPA_DATA_MemFd)));

    if (pw_stream_update_params(wayland.capture, &buffers, 1) < 0)
        capture_error("cannot request CPU-mappable buffers");
}

static void capture_process(void* data)
{
    (void)data;

    struct pw_buffer* buffer;
    struct pw_buffer* latest = NULL;

    while ((buffer = pw_stream_dequeue_buffer(wayland.capture)) != NULL) {
        if (latest)
            pw_stream_queue_buffer(wayland.capture, latest);
        latest = buffer;
    }

    if (!latest)
        return;

    struct spa_buffer* frame = latest->buffer;

    if (wayland.stopped)
        goto done;

    if (!wayland.pixels || frame->n_datas != 1) {
        capture_error("missing format or unsupported pixel planes");
        goto done;
    }

    struct spa_data* plane  = &frame->datas[0];
    struct spa_chunk* chunk = plane->chunk;

    if (!chunk || !plane->data) {
        capture_error("pixel buffer is not CPU-mapped");
        goto done;
    }

    /* Empty buffers can be sent while the compositor has no new frame. */
    if (chunk->size == 0)
        goto done;

    uint32_t width    = wayland.format.size.width;
    uint32_t height   = wayland.format.size.height;
    uint64_t row_size = (uint64_t)width * 4;
    uint64_t required = chunk->stride > 0
        ? (uint64_t)(height - 1) * chunk->stride + row_size : 0;

    if (chunk->stride < (int32_t)row_size ||
        chunk->offset > plane->maxsize ||
        chunk->size > plane->maxsize - chunk->offset ||
        required > chunk->size) {
        capture_error("invalid pixel buffer stride or size");
        goto done;
    }

    gboolean bgr = wayland.format.format == SPA_VIDEO_FORMAT_BGRx ||
                   wayland.format.format == SPA_VIDEO_FORMAT_BGRA;

    for (uint32_t y = 0; y < height; y++) {
        const uint8_t* source = (const uint8_t*)plane->data + chunk->offset +
                                (size_t)y * chunk->stride;
        uint8_t* row = wayland.pixels + (size_t)y * width * 4;

        for (uint32_t x = 0; x < width; x++) {
            row[x * 4]     = source[x * 4 + (bgr ? 2 : 0)];
            row[x * 4 + 1] = source[x * 4 + 1];
            row[x * 4 + 2] = source[x * 4 + (bgr ? 0 : 2)];
            row[x * 4 + 3] = 0;
        }
    }

    wayland.frame_ready = TRUE;
done:
    pw_stream_queue_buffer(wayland.capture, latest);
}

static const struct pw_core_events capture_core_events = {
    PW_VERSION_CORE_EVENTS,
    .error = capture_core_error,
};

static const struct pw_stream_events capture_events = {
    PW_VERSION_STREAM_EVENTS,
    .state_changed = capture_state_changed,
    .param_changed = capture_format_changed,
    .process       = capture_process,
};

static gboolean wayland_init_pointer_mode(void)
{
    GError* error = NULL;

    GVariant* reply = g_dbus_connection_call_sync(
        wayland.bus, DISPLAY_CONFIG, DISPLAY_PATH,
        DISPLAY_CONFIG, "GetCurrentState", NULL,
        G_VARIANT_TYPE("(u**a{sv})"),
        G_DBUS_CALL_FLAGS_NONE, 5000, NULL, &error);

    if (!reply) {
        rfbErr("Cannot query display scaling: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    GVariant* properties = g_variant_get_child_value(reply, 3);
    GVariant* layout     = g_variant_lookup_value(properties, "layout-mode", NULL);
    guint32 layout_mode  = 1;

    if (layout) {
        layout_mode = g_variant_is_of_type(layout, G_VARIANT_TYPE_UINT32)
            ? g_variant_get_uint32(layout)
            : 0;

        g_variant_unref(layout);
    }

    g_variant_unref(properties);
    g_variant_unref(reply);

    if (layout_mode != 1 && layout_mode != 2) {
        rfbErr("Invalid display layout mode\n");
        return FALSE;
    }

    wayland.relative_pointer_motion = layout_mode == 1;

    return TRUE;
}

static gboolean wayland_init(void)
{
    GError* error = NULL;
    GVariantBuilder options;
    GVariant* result;

    wayland.bus = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, &error);

    if (!wayland.bus) {
        rfbErr("Cannot connect to session bus: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&options, "{sv}", "session_handle_token", g_variant_new_string("remote"));

    result = portal_request(REMOTE_DESKTOP, "CreateSession", &options);

    if (!result)
        return FALSE;

    gboolean valid = g_variant_lookup(result, "session_handle", "s", &wayland.session);
    g_variant_unref(result);

    if (!valid || !g_variant_is_object_path(wayland.session)) {
        rfbErr("Wayland portal returned no session handle\n");
        g_clear_pointer(&wayland.session, g_free);
        return FALSE;
    }

    wayland.closed_subscription = g_dbus_connection_signal_subscribe(
        wayland.bus, PORTAL_BUS, "org.freedesktop.portal.Session", "Closed",
        wayland.session, NULL, G_DBUS_SIGNAL_FLAGS_NONE, portal_session_closed, NULL, NULL);

    g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&options, "{sv}", "types", g_variant_new_uint32(3));

    if (!portal_add_persistence(&options)) {
        g_variant_builder_clear(&options);
        return FALSE;
    }

    result = portal_request(REMOTE_DESKTOP, "SelectDevices", &options);

    if (!result)
        return FALSE;

    g_variant_unref(result);

    GVariant* reply = g_dbus_connection_call_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH,
        "org.freedesktop.DBus.Properties", "Get",
        g_variant_new("(ss)", SCREEN_CAST, "AvailableCursorModes"),
        G_VARIANT_TYPE("(v)"), G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

    if (!reply) {
        rfbErr("Cannot query cursor modes: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    GVariant* modes;
    g_variant_get(reply, "(v)", &modes);

    gboolean embedded = g_variant_is_of_type(modes, G_VARIANT_TYPE_UINT32) &&
                        (g_variant_get_uint32(modes) & 2u) != 0;

    g_variant_unref(modes);
    g_variant_unref(reply);

    if (!embedded) {
        rfbLog("Portal does not support embedded cursor capture\n");
    }

    g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&options, "{sv}", "types", g_variant_new_uint32(1));
    g_variant_builder_add(&options, "{sv}", "multiple", g_variant_new_boolean(FALSE));
    g_variant_builder_add(&options, "{sv}", "cursor_mode", g_variant_new_uint32(2));

    result = portal_request(SCREEN_CAST, "SelectSources", &options);

    if (!result)
        return FALSE;

    g_variant_unref(result);

    clipboard_init();

    g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);

    result = portal_request(REMOTE_DESKTOP, "Start", &options);

    if (!result)
        return FALSE;

    clipboard.enabled = FALSE;

    if (clipboard.requested) {
        gboolean granted = FALSE;

        if (g_variant_lookup(result, "clipboard_enabled", "b", &granted) && granted) {
            clipboard.enabled = TRUE;
        } else {
            rfbLog("Clipboard access was not granted by the portal; "
                   "continuing without clipboard support\n");
        }
    }

    if (!portal_save_token(result)) {
        g_variant_unref(result);
        return FALSE;
    }

    guint32 devices   = 0;
    GVariant* streams = g_variant_lookup_value(result, "streams", G_VARIANT_TYPE("a(ua{sv})"));
    valid             = g_variant_lookup(result, "devices", "u", &devices) && (devices & 3) == 3;

    if (streams && g_variant_n_children(streams) == 1) {
        GVariant* stream     = g_variant_get_child_value(streams, 0);
        GVariant* properties = g_variant_get_child_value(stream, 1);

        g_variant_get_child(stream, 0, "u", &wayland.stream);
        g_variant_lookup(properties, "size", "(ii)", &wayland.logical_width, &wayland.logical_height);

        g_variant_unref(properties);
        g_variant_unref(stream);
    } else
        valid = FALSE;

    if (streams)
        g_variant_unref(streams);
    g_variant_unref(result);

    if (!valid) {
        rfbErr("Wayland requires one monitor and keyboard/pointer permission\n");
        return FALSE;
    }

    if (!wayland_init_pointer_mode())
        return FALSE;

    GUnixFDList* fds = NULL;

    result = g_dbus_connection_call_with_unix_fd_list_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH, SCREEN_CAST, "OpenPipeWireRemote",
        g_variant_new("(oa{sv})", wayland.session, NULL), G_VARIANT_TYPE("(h)"),
        G_DBUS_CALL_FLAGS_NONE, -1, NULL, &fds, NULL, &error);

    if (result) {
        gint32 index;
        g_variant_get(result, "(h)", &index);

        if (fds)
            wayland.fd = g_unix_fd_list_get(fds, index, &error);

        g_variant_unref(result);
    }

    if (fds)
        g_object_unref(fds);

    if (wayland.fd < 0) {
        rfbErr("Cannot open PipeWire remote: %s\n",
               error ? error->message : "no file descriptor returned");
        g_clear_error(&error);
        return FALSE;
    }

    pw_init(NULL, NULL);
    wayland.loop = pw_main_loop_new(NULL);

    if (!wayland.loop) {
        capture_error("cannot create PipeWire loop");
        return FALSE;
    }

    pw_loop_enter(pw_main_loop_get_loop(wayland.loop));
    wayland.context = pw_context_new(pw_main_loop_get_loop(wayland.loop), NULL, 0);

    if (!wayland.context) {
        capture_error("cannot create PipeWire context");
        return FALSE;
    }

    /* PipeWire takes ownership of the portal's file descriptor. */
    int fd       = wayland.fd;
    wayland.fd   = -1;
    wayland.core = pw_context_connect_fd(wayland.context, fd, NULL, 0);

    if (!wayland.core) {
        capture_error("cannot connect to portal PipeWire remote");
        return FALSE;
    }

    pw_core_add_listener(wayland.core, &wayland.core_listener, &capture_core_events, NULL);

    wayland.capture = pw_stream_new(wayland.core, "Remote screen capture",
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Video",
                          PW_KEY_MEDIA_CATEGORY, "Capture",
                          PW_KEY_MEDIA_ROLE, "Screen", NULL));

    if (!wayland.capture) {
        capture_error("cannot create PipeWire stream");
        return FALSE;
    }

    pw_stream_add_listener(wayland.capture, &wayland.stream_listener, &capture_events, NULL);

    uint8_t storage[512];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(storage, sizeof(storage));

    const struct spa_pod* format = spa_pod_builder_add_object(
        &builder, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat,
        SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video),
        SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw),
        SPA_FORMAT_VIDEO_format, SPA_POD_CHOICE_ENUM_Id(4,
            SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_RGBx,
            SPA_VIDEO_FORMAT_BGRA, SPA_VIDEO_FORMAT_RGBA));

    if (pw_stream_connect(wayland.capture, PW_DIRECTION_INPUT, wayland.stream,
                          PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS,
                          &format, 1) < 0) {
        capture_error("cannot start PipeWire capture");
        return FALSE;
    }

    /* Negotiate the fixed dimensions and obtain pixels before setting up RFB. */
    gint64 deadline = g_get_monotonic_time() + 30 * G_TIME_SPAN_SECOND;

    while (!wayland.stopped && !wayland.frame_ready) {
        while (g_main_context_iteration(NULL, FALSE)) {}

        if (wayland.stopped)
            break;

        int res = pw_loop_iterate(pw_main_loop_get_loop(wayland.loop), 10);

        if (res < 0 && res != -EINTR) {
            capture_error(spa_strerror(res));
            return FALSE;
        }

        if (!wayland.frame_ready && g_get_monotonic_time() >= deadline) {
            capture_error("timed out waiting for the first frame");
            return FALSE;
        }
    }

    return !wayland.stopped;
}

static void wayland_notify(const char* method, GVariant* parameters)
{
    if (wayland.stopped) {
        g_variant_unref(g_variant_ref_sink(parameters));
        return;
    }

    GError* error = NULL;

    GVariant* reply = g_dbus_connection_call_sync(
        wayland.bus, PORTAL_BUS, PORTAL_PATH, REMOTE_DESKTOP, method, parameters,
        G_VARIANT_TYPE_UNIT, G_DBUS_CALL_FLAGS_NONE, -1, NULL, &error);

    if (reply)
        g_variant_unref(reply);
    else {
        rfbErr("Wayland %s failed: %s\n", method, error->message);
        g_clear_error(&error);
        wayland.stopped = TRUE;
        wayland.failed  = TRUE;
    }
}

static void dirty_copy(const uint8_t* data, int width, int height, int nbytes)
{
    for (int y = 0; y < height; y++)
    {
        rfbBool dirty = FALSE;

        for (int x = 0; x < width; x++)
        {
            const void* s1 = &rfbScreen->frameBuffer[(y*width+x)*nbytes];
            const void* s2 = &data[(y*width+x)*nbytes];

            if (memcmp(s1, s2, nbytes) != 0)
            {
                dirty = TRUE;
                break;
            }
        }

        if (dirty)
        {
            memcpy(&rfbScreen->frameBuffer[y*width*nbytes], &data[y*width*nbytes], width*nbytes);
            rfbMarkRectAsModified(rfbScreen, 0, y, width, y+1);
        }
    }
}

static void convert_bgrx_to_rgb(const uint8_t* in, uint16_t width, uint16_t height, uint8_t* buff)
{
    for (uint16_t y = 0; y < height; y++)
    {
        for(uint16_t x = 0; x < width; x++)
        {
            buff[(y*width+x)*4]     = in[(y*width+x)*4 + 2];
            buff[(y*width+x)*4 + 1] = in[(y*width+x)*4 + 1];
            buff[(y*width+x)*4 + 2] = in[(y*width+x)*4];
        }
    }
}

static void x11_get_window_size(xcb_connection_t* conn, xcb_window_t window, uint16_t* width, uint16_t* height)
{
    xcb_get_geometry_cookie_t cookie = xcb_get_geometry(conn, window);
    xcb_get_geometry_reply_t* reply  = xcb_get_geometry_reply(conn, cookie, NULL);

    *width  = reply->width;
    *height = reply->height;

    free(reply);
}

static void x11_get_window_image(xcb_connection_t* conn, xcb_window_t window, uint8_t* buff)
{
    uint16_t width  = 0;
    uint16_t height = 0;

    x11_get_window_size(conn, window, &width, &height);

    xcb_get_image_cookie_t cookie = xcb_get_image(conn, XCB_IMAGE_FORMAT_Z_PIXMAP, window, 0, 0, width, height, UINT32_MAX);

    xcb_generic_error_t* error    = NULL;
    xcb_get_image_reply_t* reply  = xcb_get_image_reply(conn, cookie, NULL);

    if (!reply) {
        if (error)
            rfbErr("X11 capture failed (error %u)\n", error->error_code);
        else
            rfbErr("X11 capture returned no reply\n");
        free(error);
        return;
    }

    free(error);

    const uint8_t* data = xcb_get_image_data(reply);

    if (!data) {
        rfbErr("X11 capture returned missing or incomplete pixel data\n");
        free(reply);
        return;
    }

    convert_bgrx_to_rgb(data, width, height, buff);
    free(reply);
}

static void x11_send_keycode(xcb_connection_t *conn, xcb_keycode_t keycode, int press) 
{
    xcb_test_fake_input(conn, press ? XCB_KEY_PRESS : XCB_KEY_RELEASE, keycode, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
    xcb_flush(conn);
}

static void x11_send_keysym(xcb_connection_t* conn, xcb_keysym_t keysym, int press)
{
    xcb_key_symbols_t* symbols = xcb_key_symbols_alloc(conn);

    if (!symbols) {
        rfbErr("Cannot allocate X11 key symbols\n");
        return;
    }

    xcb_keycode_t* codes = xcb_key_symbols_get_keycode(symbols, keysym);

    if (codes && codes[0] != XCB_NO_SYMBOL)
        x11_send_keycode(conn, codes[0], press);
    else
        rfbErr("No X11 keycode for keysym 0x%x\n", (unsigned)keysym);

    free(codes);
    xcb_key_symbols_free(symbols);
}

static void x11_send_button(xcb_connection_t *conn, xcb_button_t button, int press)
{
    xcb_test_fake_input(conn, press ? XCB_BUTTON_PRESS : XCB_BUTTON_RELEASE, button, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
    xcb_flush(conn);
}

static void x11_send_motion(xcb_connection_t *conn, int16_t x, int16_t y)
{
    xcb_test_fake_input(conn, XCB_MOTION_NOTIFY, 0, XCB_CURRENT_TIME, XCB_NONE, x, y, 0);
    xcb_flush(conn);
}

static void x11_release_ctrl_c(xcb_connection_t *conn)
{
    x11_send_keysym(conn, XK_c, 0);
    x11_send_keysym(conn, XK_C, 0);
    x11_send_keysym(conn, XK_Control_L, 0);
    x11_send_keysym(conn, XK_Control_R, 0);
}

static void key_callback(rfbBool down, rfbKeySym keySym, rfbClientPtr client)
{
    (void)(client);

    if (wayland.session) {
        wayland_notify("NotifyKeyboardKeysym",
                       g_variant_new("(oa{sv}iu)", wayland.session, NULL,
                                     (gint32)keySym, down ? 1u : 0u));
        return;
    }

    x11_send_keysym(conn, keySym, (int)down);
}

static void mouse_callback(int buttonMask, int x, int y, rfbClientPtr client)
{
    if (wayland.session) {
        const int masks[]   = { BUTTON_MASK_LEFT, BUTTON_MASK_MIDDLE, BUTTON_MASK_RIGHT };
        const int buttons[] = { BTN_LEFT, BTN_MIDDLE, BTN_RIGHT };

        double logical_x = wayland.logical_width > 0
            ? (double)x * wayland.logical_width / client->screen->width : (double)x;

        double logical_y = wayland.logical_height > 0
            ? (double)y * wayland.logical_height / client->screen->height : (double)y;

        if (wayland.relative_pointer_motion) {
            if (!wayland.pointer_initialized) {
                wayland_notify("NotifyPointerMotion",
                               g_variant_new("(oa{sv}dd)", wayland.session, NULL,
                                             2.0 * wayland.logical_width,
                                             2.0 * wayland.logical_height));

                wayland.pointer_x           = wayland.logical_width  - 1.0;
                wayland.pointer_y           = wayland.logical_height - 1.0;
                wayland.pointer_initialized = TRUE;
            }

            double dx = logical_x - wayland.pointer_x;
            double dy = logical_y - wayland.pointer_y;

            if (dx != 0.0 || dy != 0.0)
                wayland_notify("NotifyPointerMotion",
                               g_variant_new("(oa{sv}dd)", wayland.session, NULL, dx, dy));

            wayland.pointer_x = logical_x;
            wayland.pointer_y = logical_y;
        } else {
            wayland_notify("NotifyPointerMotionAbsolute",
                           g_variant_new("(oa{sv}udd)", wayland.session, NULL,
                                         wayland.stream, logical_x, logical_y));
        }

        for (size_t i = 0; i < sizeof(masks) / sizeof(masks[0]); i++) {
            if ((buttonMask ^ wayland.buttons) & masks[i])
                wayland_notify("NotifyPointerButton",
                               g_variant_new("(oa{sv}iu)", wayland.session, NULL,
                                             buttons[i], (buttonMask & masks[i]) ? 1u : 0u));
        }

        int pressed = buttonMask & ~wayland.buttons;

        if (pressed & (BUTTON_MASK_UP | BUTTON_MASK_DOWN))
            wayland_notify("NotifyPointerAxisDiscrete",
                           g_variant_new("(oa{sv}ui)", wayland.session, NULL, 0u,
                                         (pressed & BUTTON_MASK_UP) ? -1 : 1));

        wayland.buttons = buttonMask;
        return;
    }

    x11_send_button(conn, X11_BUTTON_LEFT,   !!(buttonMask & BUTTON_MASK_LEFT));
    x11_send_button(conn, X11_BUTTON_MIDDLE, !!(buttonMask & BUTTON_MASK_MIDDLE));
    x11_send_button(conn, X11_BUTTON_RIGHT,  !!(buttonMask & BUTTON_MASK_RIGHT));
    x11_send_button(conn, X11_BUTTON_UP,     !!(buttonMask & BUTTON_MASK_UP));
    x11_send_button(conn, X11_BUTTON_DOWN,   !!(buttonMask & BUTTON_MASK_DOWN));

    x11_send_motion(conn, (int16_t)x, (int16_t)y);
}

static gboolean setCwd(void)
{
    GError* error    = NULL;
    char* executable = g_file_read_link("/proc/self/exe", &error);

    if (!executable) {
        rfbErr("Cannot locate executable: %s\n", error->message);
        g_clear_error(&error);
        return FALSE;
    }

    char* directory = g_path_get_dirname(executable);
    g_free(executable);

    if (chdir(directory) != 0) {
        rfbErr("Cannot change directory to %s: %s\n", directory, strerror(errno));
        g_free(directory);
        return FALSE;
    }

    g_free(directory);
    return TRUE;
}

static void* timeoutHandler(void* param)
{
    sleep(MAX_WAIT_TIME_SEC);

    if (!clientConnected)
    {
        rfbLog("Timeout reached, no client connected\n");
        rfbShutdownServer(rfbScreen, TRUE);
    }

    return NULL;
}

static void signalHandler(int sig)
{
    rfbShutdownServer(rfbScreen, TRUE);
}

static void clientGone(rfbClientPtr cl)
{
    rfbShutdownServer(cl->screen, TRUE);
}

static enum rfbNewClientAction newClient(rfbClientPtr cl)
{
    if (clientConnected)
        return RFB_CLIENT_REFUSE;

    clientConnected = TRUE;

    cl->clientGoneHook = clientGone;
    return RFB_CLIENT_ACCEPT;
}

static void screen_common_setup(int width, int height)
{
    rfbScreen->port = 5901;

    rfbScreen->frameBuffer = malloc(width * height * 4);

    rfbScreen->newClientHook = newClient;

    rfbScreen->desktopName    = "Remote";
    rfbScreen->neverShared    = TRUE;
    rfbScreen->dontDisconnect = TRUE;
    rfbScreen->kbdAddEvent    = key_callback;
    rfbScreen->ptrAddEvent    = mouse_callback;

    rfbScreen->deferUpdateTime   = 0;
    rfbScreen->maxRectsPerUpdate = 500;

    if (clipboard.enabled)
        rfbScreen->setXCutTextUTF8 = handleClientXCutText;
}

static void handlers_common_setup(void)
{
    pthread_t timeoutThread;
    pthread_create(&timeoutThread, NULL, timeoutHandler, NULL);
    pthread_detach(timeoutThread);

    struct sigaction sa = {};
    sa.sa_handler = signalHandler;
    sigemptyset(&sa.sa_mask);

    sigaction(SIGINT,  &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGHUP,  &sa, NULL);
    sigaction(SIGQUIT, &sa, NULL);
}

static int wayland_main(int argc, char* argv[])
{
    if (!wayland_init())
        return 1;

    int width  = (int)wayland.format.size.width;
    int height = (int)wayland.format.size.height;

    rfbScreen = rfbGetScreen(&argc, argv, width, height, 8, 3, 4);

    if (!rfbScreen)
        return 1;

    screen_common_setup((int)width, (int)height);

    memcpy(rfbScreen->frameBuffer, wayland.pixels, (size_t)width * height * 4);
    wayland.frame_ready = FALSE;

    rfbInitServer(rfbScreen);

    if (rfbScreen->listenSock == RFB_INVALID_SOCKET)
    {
        rfbLog("Failed to start server\n");
        return 1;
    }

    if (!clipboard_start()) {
        rfbLog("Failed to start clipboard\n");
        return 1;
    }

    handlers_common_setup();

    rfbRunEventLoop(rfbScreen, -1, TRUE);

    while (!wayland.stopped && rfbIsActive(rfbScreen)) {
        while (g_main_context_iteration(NULL, FALSE)) {}

        if (wayland.stopped)
            break;

        int result = pw_loop_iterate(pw_main_loop_get_loop(wayland.loop), 10);

        if (result < 0 && result != -EINTR) {
            capture_error("failed to capture frame\n");
        }

        if (wayland.stopped)
            break;

        if (wayland.frame_ready) {
            dirty_copy(wayland.pixels, width, height, 4);
            wayland.frame_ready = FALSE;
        }
    }

    clipboard_stop();

    if (rfbIsActive(rfbScreen)) {
        rfbShutdownServer(rfbScreen, TRUE);
    }

    free(rfbScreen->frameBuffer);
    rfbScreenCleanup(rfbScreen);
    wayland_cleanup();

    return wayland.failed ? 1 : 0;
}

static int x11_main(int argc, char* argv[])
{
    rfbLog("X11 clipboard is unsupported for now\n");

    conn = xcb_connect(NULL, NULL);

    if (xcb_connection_has_error(conn))
    {
        rfbErr("Cannot connect to X11\n");
        return 1;
    }

    const xcb_setup_t* setup   = xcb_get_setup(conn);
    xcb_screen_iterator_t iter = xcb_setup_roots_iterator(setup);

    xcb_screen_t* screen = iter.data;
    xcb_window_t root    = screen->root;

    int16_t width;
    int16_t height;
    x11_get_window_size(conn, root, &width, &height);

    void* frameBuffer = malloc(width * height * 4);

    rfbScreen = rfbGetScreen(&argc, argv, (int)width, (int)height, 8, 3, 4);

    if (!rfbScreen)
        return 1;

    screen_common_setup((int)width, (int)height);

    rfbInitServer(rfbScreen);

    if (rfbScreen->listenSock == RFB_INVALID_SOCKET)
    {
        rfbLog("Failed to start server\n");
        return 1;
    }

    handlers_common_setup();

    rfbRunEventLoop(rfbScreen, -1, TRUE);

    while (rfbIsActive(rfbScreen))
    {
        x11_get_window_image(conn, root, (uint8_t*)frameBuffer);
        dirty_copy((uint8_t*)frameBuffer, (int)width, (int)height, 4);
    }

    free(rfbScreen->frameBuffer);
    free(frameBuffer);
    rfbScreenCleanup(rfbScreen);
    x11_release_ctrl_c(conn);
    xcb_disconnect(conn);

    return 0;
}

int main(int argc, char* argv[])
{
    const char* session_override = NULL;

    for (int i = 1; i < argc; i++)
    {
        if (strcmp(argv[i], "-logEnable") == 0)
        {
            rfbLogEnable(TRUE);
        }
        else if (strcmp(argv[i], "-session") == 0)
        {
            if (i + 1 >= argc ||
                (strcmp(argv[i + 1], "wayland") != 0 &&
                 strcmp(argv[i + 1], "x11") != 0))
            {
                rfbErr("Usage: %s [-session wayland|x11]\n", argv[0]);
                return 1;
            }

            session_override = argv[++i];
        }
    }

    if (!setCwd())
        return 1;

    rfbLog("Remote start\n");

    int exit_code;

    const char* session_type = session_override
        ? session_override
        : getenv("XDG_SESSION_TYPE");

    if ((session_type && strcmp(session_type, "wayland") == 0) ||
        (!session_type && getenv("WAYLAND_DISPLAY")))
        exit_code = wayland_main(argc, argv);
    else
        exit_code = x11_main(argc, argv);

    system("gio mount --unmount-scheme=smb > /dev/null 2>&1");

    rfbLog("Remote done\n");

    return exit_code;
}
