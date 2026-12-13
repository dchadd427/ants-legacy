// The drawing of the start menu (start_menu.hpp). Everything on the screen comes from what the game already has: the `sm_screen` background of the original's Single / Multi
// screen (the orange tiles and the green frame), the ants of the setup screen's portraits, the game's TrueType face, and boxes and buttons that are made of the colors of
// the original's own button and box pictures (the pictures themselves carry their labels, so a button with a label of its own is built from the same palette: a one pixel
// outline, a face of the button's green, a light edge on the top and the left, a dark one on the bottom and the right, and the dark red drop shadow).

#include <algorithm>

#include "ants_app/start_menu.hpp"
#include "ants_app/text_layout.hpp"
#include "ants_app/ui_anim.hpp"
#include "ants_app/wide_page.hpp"

namespace ants::app {

namespace {

using assets::ColorRGBA;

// The palette of the original's buttons and boxes (read from the pictures of leave1, start1 and the setup screen's text boxes)
const ColorRGBA kOutline{7, 11, 15, 255};
const ColorRGBA kFace{43, 99, 87, 255};
const ColorRGBA kFaceHover{52, 124, 102, 255};
const ColorRGBA kFacePressed{35, 81, 71, 255};
const ColorRGBA kFacePrimary{50, 122, 102, 255};
const ColorRGBA kFacePrimaryHover{62, 146, 120, 255};
const ColorRGBA kEdgeLight{115, 191, 155, 255};
const ColorRGBA kEdgePrimaryLight{150, 224, 190, 255};
const ColorRGBA kEdgeLight2{59, 151, 111, 255};
const ColorRGBA kEdgeDark{23, 83, 63, 255};
const ColorRGBA kEdgeDarker{19, 51, 35, 255};
const ColorRGBA kShadow{183, 11, 27, 255};
const ColorRGBA kBoxFrame{43, 95, 67, 255};
const ColorRGBA kBoxFrameDark{35, 71, 47, 255};
const ColorRGBA kOrange{219, 75, 19, 255};
const ColorRGBA kCream{239, 231, 223, 255};                // the color of every label of the original's screens (0xdfe7ef)
const ColorRGBA kWhite{251, 251, 255, 255};
const ColorRGBA kBad{255, 112, 100, 255};
const ColorRGBA kDimOnBox{170, 182, 190, 255};
const ColorRGBA kInk{7, 11, 15, 255};                      // text on the orange: the black of the boxes
const ColorRGBA kInkDim{70, 24, 10, 255};

constexpr int32_t kPad = 8;

ColorRGBA ink_color(MenuTone tone) {
    switch (tone) {
        case MenuTone::Dim: return kInkDim;
        case MenuTone::Bad: return ColorRGBA{119, 0, 0, 255};
        case MenuTone::Normal: break;
    }
    return kInk;
}

ColorRGBA box_text_color(MenuTone tone) {
    switch (tone) {
        case MenuTone::Dim: return kDimOnBox;
        case MenuTone::Bad: return kBad;
        case MenuTone::Normal: break;
    }
    return kCream;
}

// A raised plate: the outline, the face, the light edge on the top and the left, the dark edge on the bottom and the right, the drop shadow
void draw_plate(IRenderer& r, const ButtonRect& b, const ColorRGBA& face, bool raised, bool bright) {
    const ColorRGBA light1 = raised ? (bright ? kWhite : kEdgeLight) : kEdgeDarker;
    const ColorRGBA light2 = raised ? kEdgeLight2 : kEdgeDark;
    const ColorRGBA dark1 = raised ? kEdgeDarker : kEdgeLight2;
    const ColorRGBA dark2 = raised ? kEdgeDark : kEdgeLight;
    r.fill_rect(b.x + 1, b.y + b.h, b.w, 1, kShadow);                              // the drop shadow: one pixel below and to the right
    r.fill_rect(b.x + b.w, b.y + 1, 1, b.h, kShadow);
    r.fill_rect(b.x, b.y, b.w, b.h, kOutline);
    r.fill_rect(b.x + 1, b.y + 1, b.w - 2, b.h - 2, face);
    r.fill_rect(b.x + 1, b.y + 1, b.w - 2, 1, light1);                             // top
    r.fill_rect(b.x + 1, b.y + 2, b.w - 2, 1, light2);
    r.fill_rect(b.x + 1, b.y + 1, 1, b.h - 2, light2);                             // left
    r.fill_rect(b.x + 1, b.y + b.h - 2, b.w - 2, 1, dark2);                        // bottom
    r.fill_rect(b.x + 1, b.y + b.h - 3, b.w - 2, 1, dark1);
    r.fill_rect(b.x + b.w - 2, b.y + 1, 1, b.h - 2, dark2);                        // right
}

// A dark box set into the screen (the setup screen's map name, info and status boxes): the black inside, the green frame, a light edge on the top and the left
void draw_inset(IRenderer& r, const ButtonRect& b, bool focused) {
    r.fill_rect(b.x + 1, b.y + b.h, b.w, 1, kShadow);
    r.fill_rect(b.x + b.w, b.y + 1, 1, b.h, kShadow);
    r.fill_rect(b.x, b.y, b.w, b.h, kBoxFrameDark);
    r.fill_rect(b.x + 1, b.y + 1, b.w - 2, b.h - 2, focused ? kEdgeLight2 : kFace);
    r.fill_rect(b.x + 1, b.y + 1, b.w - 2, 1, kEdgeLight2);
    r.fill_rect(b.x + 1, b.y + 1, 1, b.h - 2, kEdgeLight2);
    r.fill_rect(b.x + 1, b.y + b.h - 2, b.w - 2, 1, kBoxFrame);
    r.fill_rect(b.x + b.w - 2, b.y + 1, 1, b.h - 2, kBoxFrame);
    r.fill_rect(b.x + 3, b.y + 3, b.w - 6, b.h - 6, kInk);
}

// A text as the original's one-line labels cut it: cut at the right edge of the box
void draw_cut(IRenderer& r, const std::string& text, int32_t x, int32_t y, int32_t width, const ColorRGBA& color, FontSize size, bool centered) {
    const std::string shown = fit_text(r, text, width, size);
    const int32_t w = r.get_text_width(shown, size);
    r.draw_text(shown, centered ? x + (width - w) / 2 : x, y, color, size);
}

// A text centred in a box of its own height both ways
void draw_centered_line(IRenderer& r, const std::string& text, const ButtonRect& box, const ColorRGBA& color, FontSize size, int32_t dy = 0) {
    const int32_t cell = font_cell_height(size);
    draw_cut(r, text, box.x + kPad, box.y + (box.h - cell) / 2 + dy, box.w - 2 * kPad, color, size, true);
}

// A wrapped text in a box: lines of the original's wrap, as many as the box holds; what does not fit is cut (the last line that fits ends with "...")
void draw_wrapped(IRenderer& r, const std::string& text, const ButtonRect& box, const ColorRGBA& color, FontSize size, bool centered, bool vcenter = false) {
    const int32_t pitch = font_cell_height(size);
    const int32_t max_lines = std::max(1, box.h / pitch);
    std::vector<std::string> lines = wrap_label_text(r, text, box.w, size);
    if (lines.size() > static_cast<size_t>(max_lines)) {
        lines.resize(static_cast<size_t>(max_lines));
        std::string& last = lines.back();
        while (!last.empty() && r.get_text_width(last + "...", size) > box.w) last.pop_back();
        last += "...";
    }
    int32_t y = vcenter ? box.y + std::max(0, (box.h - static_cast<int32_t>(lines.size()) * pitch) / 2) : box.y;
    for (const std::string& line : lines) {
        const std::string shown = fit_text(r, line, box.w, size);
        const int32_t w = r.get_text_width(shown, size);
        r.draw_text(shown, centered ? box.x + (box.w - w) / 2 : box.x, y, color, size);
        y += pitch;
    }
}

// A small arrow of one pixel rows, pointing left or right (the cycler's, in the style of the original's arrow buttons)
void draw_arrow(IRenderer& r, bool left, int32_t cx, int32_t cy, const ColorRGBA& color) {
    for (int32_t i = 0; i < 6; ++i) {
        const int32_t half = i;                                                    // the arrow is 6 wide and 11 high
        const int32_t x = left ? cx - 3 + i : cx + 2 - i;
        r.fill_rect(x, cy - half, 1, 2 * half + 1, color);
    }
}

void draw_background(IRenderer& r, const assets::AssetArchive& archive) {
    const auto* anim = archive.find_animation("sm_screen");
    if (anim != nullptr && !anim->subitems.empty()) {
        const auto& frames = anim->subitems[0].frames;
        for (size_t i = frames.size(); i-- > 0;) r.draw_sprite(frames[i].sprite_index, frames[i].dx, frames[i].dy);
    } else {
        r.fill_rect(0, 0, StartMenu::kWidth, StartMenu::kHeight, kOrange);
    }
}

// The ant of a seat: the animation of the setup screen's portrait (agst301, the color of the seat), its feet at the bottom of the box
void draw_portrait(IRenderer& r, const assets::AssetArchive& archive, const MenuElement& e, uint32_t now_ms) {
    const auto* anim = archive.find_animation("agst301");
    if (anim == nullptr || anim->subitems.empty()) return;
    const size_t frame = Renderer::get_anim_subitem_by_time(*anim, now_ms);
    const auto& parts = anim->subitems[frame].frames;
    const int32_t ox = e.rect.x + e.rect.w / 2;
    const int32_t oy = e.rect.y + e.rect.h - 6;
    r.set_hud_team(e.team);
    for (size_t k = parts.size(); k-- > 0;) r.draw_sprite(parts[k].sprite_index, ox + parts[k].dx, oy + parts[k].dy);
    r.set_hud_team(0);
}

void draw_button(IRenderer& r, const MenuElement& e) {
    const bool raised = !e.pressed;
    const bool primary = e.id == MenuId::Single;
    const ColorRGBA& face = e.pressed ? kFacePressed
        : (primary ? (e.selected ? kFacePrimaryHover : kFacePrimary)
                   : (e.selected ? kFaceHover : kFace));
    draw_plate(r, e.rect, face, raised, e.selected);
    if (primary && raised && !e.selected) {
        r.fill_rect(e.rect.x + 1, e.rect.y + 1, e.rect.w - 2, 1, kEdgePrimaryLight);
    }
    const ColorRGBA text = (e.selected || primary) ? kWhite : kCream;
    draw_centered_line(r, e.text, e.rect, text, e.font, e.pressed ? 1 : 0);
}

void draw_cycler(IRenderer& r, const MenuElement& e) {
    const ColorRGBA& face = e.pressed ? kFacePressed : (e.selected ? kFaceHover : kFace);
    draw_plate(r, e.rect, face, !e.pressed, e.selected);
    const ColorRGBA text = e.selected ? kWhite : kCream;
    const int32_t cy = e.rect.y + e.rect.h / 2 + (e.pressed ? 1 : 0);
    draw_arrow(r, true, e.rect.x + 18, cy, text);
    draw_arrow(r, false, e.rect.x + e.rect.w - 18, cy, text);
    ButtonRect inner = e.rect;
    inner.x += 28;
    inner.w -= 56;
    draw_centered_line(r, e.value, inner, text, e.font, e.pressed ? 1 : 0);
}

void draw_field(IRenderer& r, const MenuElement& e) {
    draw_inset(r, e.rect, false);
    const FontSize size = e.font;
    const int32_t cell = font_cell_height(size);
    const int32_t x = e.rect.x + 8;
    const int32_t y = e.rect.y + (e.rect.h - cell) / 2;
    const int32_t width = e.rect.w - 16;
    if (e.all_selected) {                                                         // selected text: its width on a face of the button's green
        const std::string shown = fit_text(r, e.text, width - r.get_text_width("_", size), size);
        r.fill_rect(x - 2, e.rect.y + 5, r.get_text_width(shown, size) + 4, e.rect.h - 10, kFace);
    }
    draw_edit_line(r, e.text, x, y, width, e.selected, e.caret && !e.all_selected, e.all_selected ? kWhite : kCream, size);
    if (e.selected) {                                                              // the field that has the focus: a light frame
        r.draw_rect(e.rect.x + 1, e.rect.y + 1, e.rect.w - 2, e.rect.h - 2, kEdgeLight);
    }
}

void draw_notice(IRenderer& r, const MenuElement& e) {
    draw_inset(r, e.rect, false);
    ButtonRect inner{e.rect.x + 10, e.rect.y + 7, e.rect.w - 20, e.rect.h - 14};
    draw_wrapped(r, e.text, inner, box_text_color(e.tone), e.font, true, true);
}

void draw_code(IRenderer& r, const MenuElement& e) {
    draw_inset(r, e.rect, false);
    FontSize size = FontSize::Px35;
    const int32_t width = e.rect.w - 24;
    if (r.get_text_width(e.text, size) > width) size = FontSize::Px24;
    if (r.get_text_width(e.text, size) > width) size = FontSize::Px18;
    draw_centered_line(r, e.text, ButtonRect{e.rect.x + 4, e.rect.y, e.rect.w - 8, e.rect.h}, kCream, size);
}

void draw_title(IRenderer& r, const MenuElement& e) {
    draw_plate(r, e.rect, kFace, true, false);
    draw_centered_line(r, e.text, e.rect, kCream, e.font);
}

// Classic Framed Hero backdrop for the Main start screen: the real 1998 `ants!` logo (sprite 162 from antslogo, cropped below "Microsoft"),
// a dark inset command card behind the buttons, and 4 tight animated team ant portraits with matching team accent bars.
void draw_main_hero(IRenderer& r, const assets::AssetArchive& archive, const StartMenu& menu, const std::vector<MenuElement>& elems) {
    const int32_t dx = menu.wide_layout() ? StartMenu::kWideDx : 0;
    const int32_t top_dy = menu.wide_layout() ? StartMenu::kWideTopDy : 0;
    const int32_t mid_dy = menu.wide_layout() ? StartMenu::kWideMiddleDy : 0;
    bool has_rejoin = false;
    for (const MenuElement& e : elems) {
        if (e.id == MenuId::Rejoin) { has_rejoin = true; break; }
    }

    // Real 1998 `ants!` logo from ants.chd (sprite 162 is 593x270; y >= 48 is the pure `ants!` art on the matching orange clay)
    const int32_t logo_w = has_rejoin ? 228 : 265;
    const int32_t logo_h = has_rejoin ? 86 : 100;
    const int32_t logo_x = dx + (StartMenu::kWidth - logo_w) / 2;
    const int32_t logo_y = top_dy + (has_rejoin ? 10 : 16);
    if (archive.find_animation("antslogo") != nullptr) {
        r.draw_sprite_region(162, logo_x, logo_y, logo_w, logo_h, 0, 48, 593, 222);
    }

    // Dark inset command card behind the menu buttons
    const ButtonRect card{dx + 140, has_rejoin ? (mid_dy + 70) : (mid_dy + 104), 360, has_rejoin ? 308 : 274};
    draw_inset(r, card, false);

    // Four animated team ant portraits flanking the command card (team 0=Green, 1=Red, 2=Blue, 3=Black)
    struct HeroAnt { int32_t x; int32_t y; uint8_t team; ColorRGBA accent; uint32_t phase_ms; };
    const HeroAnt ants[4] = {
        {dx + 68,  mid_dy + 156, 0, ColorRGBA{88, 178, 128, 255}, 0},
        {dx + 68,  mid_dy + 252, 1, ColorRGBA{204, 72, 82, 255},  350},
        {dx + 520, mid_dy + 156, 2, ColorRGBA{108, 122, 212, 255}, 700},
        {dx + 520, mid_dy + 252, 3, ColorRGBA{156, 152, 164, 255}, 1050},
    };
    for (const HeroAnt& a : ants) {
        const ButtonRect box{a.x, a.y, 52, 48};
        draw_inset(r, box, false);
        r.fill_rect(box.x + 3, box.y + 3, box.w - 6, 3, a.accent);
        MenuElement portrait;
        portrait.kind = MenuKind::Portrait;
        portrait.rect = ButtonRect{box.x + 4, box.y + 4, box.w - 8, box.h - 6};
        portrait.team = a.team;
        draw_portrait(r, archive, portrait, menu.now_ms() + a.phase_ms);
    }
}

}  // anonymous namespace

void render_start_menu(IRenderer& renderer, const assets::AssetArchive& archive, const StartMenu& menu) {
    if (menu.wide_layout()) draw_wide_background(renderer, archive, PageClay::Tiles);         // the 16:9 menu: the wide clay and frame (its elements are already where the layout puts them)
    else draw_background(renderer, archive);
    const std::vector<MenuElement> elems = menu.elements();
    const bool main_hero = menu.panel() == MenuPanel::Main && archive.find_animation("antslogo") != nullptr;
    if (menu.panel() == MenuPanel::Main) draw_main_hero(renderer, archive, menu, elems);
    for (const MenuElement& e : elems) {
        if (main_hero && e.kind == MenuKind::Title) continue;                                 // replaced by the real 1998 `ants!` logo sprite
        switch (e.kind) {
            case MenuKind::Title: draw_title(renderer, e); break;
            case MenuKind::Text: draw_wrapped(renderer, e.text, e.rect, ink_color(e.tone), e.font, e.centered); break;
            case MenuKind::Notice: draw_notice(renderer, e); break;
            case MenuKind::Code: draw_code(renderer, e); break;
            case MenuKind::Button: draw_button(renderer, e); break;
            case MenuKind::Cycler: draw_cycler(renderer, e); break;
            case MenuKind::Field: draw_field(renderer, e); break;
            case MenuKind::Portrait: draw_portrait(renderer, archive, e, menu.now_ms()); break;
        }
    }
}

}  // namespace ants::app
