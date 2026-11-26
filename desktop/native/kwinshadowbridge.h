/*
 * libenghelperkwin - a deliberately tiny C ABI around KF6's KWindowShadow.
 *
 * PyQt6 has no KF6 bindings, so the compositor-side shadow is created from
 * Python through this shared library.  The shim owns a single KWindowShadow
 * plus its eight KWindowShadowTile objects; it knows nothing about the
 * application, about rounded corners or about active/inactive states.
 *
 * Threading: every function must be called from the Qt GUI thread.
 */

#ifndef ENGHELPER_KWINSHADOWBRIDGE_H
#define ENGHELPER_KWINSHADOWBRIDGE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct EhShadow EhShadow;

/* Tile indices, matching KWindowShadow's eight tile slots. */
enum {
    EH_TILE_TOP_LEFT = 0,
    EH_TILE_TOP = 1,
    EH_TILE_TOP_RIGHT = 2,
    EH_TILE_LEFT = 3,
    EH_TILE_RIGHT = 4,
    EH_TILE_BOTTOM_LEFT = 5,
    EH_TILE_BOTTOM = 6,
    EH_TILE_BOTTOM_RIGHT = 7,
};

/* Creates a shadow object.  The shadow is not attached to anything yet. */
EhShadow *eh_shadow_new(void);

/* Binds the target QWindow (QWindow*).  Must be called before create(). */
int eh_shadow_set_window(EhShadow *shadow, void *qwindow);

/*
 * Uploads one tile.  `rgba` is a tightly packed (or `stride`-strided) buffer of
 * Format_RGBA8888 pixels, un-premultiplied, `width` x `height` pixels, which is
 * copied immediately; the caller may free it right after the call.
 *
 * Returns 0 if the shadow already has platform resources (call
 * eh_shadow_destroy() first), or if the buffer is invalid.
 */
int eh_shadow_set_tile(EhShadow *shadow, int which, const uint8_t *rgba,
                       int width, int height, int stride);

/* Padding = how far the shadow sticks out of the window (logical pixels). */
int eh_shadow_set_padding(EhShadow *shadow, int left, int top, int right, int bottom);

/* Allocates the native resources.  Returns 1 on success, 0 otherwise. */
int eh_shadow_create(EhShadow *shadow);

/* Releases the native resources; tiles, padding and window may be changed again. */
void eh_shadow_destroy(EhShadow *shadow);

int eh_shadow_is_created(const EhShadow *shadow);

/* Deletes the object (implies destroy()).  The target QWindow is not touched. */
void eh_shadow_free(EhShadow *shadow);

#ifdef __cplusplus
}
#endif

#endif /* ENGHELPER_KWINSHADOWBRIDGE_H */
