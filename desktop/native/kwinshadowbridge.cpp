/*
 * libenghelperkwin - KWindowShadow bridge (see kwinshadowbridge.h).
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */

#include "kwinshadowbridge.h"

#include <KWindowShadow>

#include <QImage>
#include <QMargins>
#include <QWindow>

#include <array>
#include <cstring>

struct EhShadow {
    KWindowShadow *shadow = nullptr;
    QWindow *window = nullptr;
    QMargins padding;
    std::array<KWindowShadowTile::Ptr, 8> tiles{};
};

namespace {

void assignTile(KWindowShadow *shadow, int which, const KWindowShadowTile::Ptr &tile)
{
    switch (which) {
    case EH_TILE_TOP_LEFT:
        shadow->setTopLeftTile(tile);
        break;
    case EH_TILE_TOP:
        shadow->setTopTile(tile);
        break;
    case EH_TILE_TOP_RIGHT:
        shadow->setTopRightTile(tile);
        break;
    case EH_TILE_LEFT:
        shadow->setLeftTile(tile);
        break;
    case EH_TILE_RIGHT:
        shadow->setRightTile(tile);
        break;
    case EH_TILE_BOTTOM_LEFT:
        shadow->setBottomLeftTile(tile);
        break;
    case EH_TILE_BOTTOM:
        shadow->setBottomTile(tile);
        break;
    case EH_TILE_BOTTOM_RIGHT:
        shadow->setBottomRightTile(tile);
        break;
    default:
        break;
    }
}

} // namespace

extern "C" {

EhShadow *eh_shadow_new(void)
{
    auto *entry = new EhShadow;
    // The KWindowShadow must not be parented to a Python-owned QObject: the
    // C++ destructor would run while the Python wrapper is still alive.
    entry->shadow = new KWindowShadow(nullptr);
    return entry;
}

int eh_shadow_set_window(EhShadow *entry, void *qwindow)
{
    if (!entry || !entry->shadow || !qwindow) {
        return 0;
    }
    if (entry->shadow->isCreated()) {
        return 0;
    }
    entry->window = static_cast<QWindow *>(qwindow);
    entry->shadow->setWindow(entry->window);
    return 1;
}

int eh_shadow_set_tile(EhShadow *entry, int which, const uint8_t *rgba,
                       int width, int height, int stride)
{
    if (!entry || !entry->shadow || !rgba) {
        return 0;
    }
    if (which < 0 || which > 7 || width <= 0 || height <= 0) {
        return 0;
    }
    if (stride < width * 4) {
        return 0;
    }
    if (entry->shadow->isCreated()) {
        // KWindowShadow forbids swapping tiles once native resources exist.
        return 0;
    }

    const QImage view(rgba, width, height, stride, QImage::Format_RGBA8888);
    // Copy immediately: the caller's buffer is only valid for this call.
    const QImage image = view.copy().convertToFormat(QImage::Format_ARGB32_Premultiplied);

    auto tile = KWindowShadowTile::Ptr::create();
    tile->setImage(image);
    entry->tiles[which] = tile;
    assignTile(entry->shadow, which, tile);
    return 1;
}

int eh_shadow_set_padding(EhShadow *entry, int left, int top, int right, int bottom)
{
    if (!entry || !entry->shadow) {
        return 0;
    }
    if (entry->shadow->isCreated()) {
        return 0;
    }
    entry->padding = QMargins(left, top, right, bottom);
    entry->shadow->setPadding(entry->padding);
    return 1;
}

int eh_shadow_create(EhShadow *entry)
{
    if (!entry || !entry->shadow || !entry->window) {
        return 0;
    }
    if (entry->shadow->isCreated()) {
        return 1;
    }
    entry->shadow->setPadding(entry->padding);
    return entry->shadow->create() ? 1 : 0;
}

void eh_shadow_destroy(EhShadow *entry)
{
    if (entry && entry->shadow) {
        entry->shadow->destroy();
    }
}

int eh_shadow_is_created(const EhShadow *entry)
{
    return (entry && entry->shadow && entry->shadow->isCreated()) ? 1 : 0;
}

void eh_shadow_free(EhShadow *entry)
{
    if (!entry) {
        return;
    }
    delete entry->shadow;
    entry->shadow = nullptr;
    delete entry;
}

} // extern "C"
