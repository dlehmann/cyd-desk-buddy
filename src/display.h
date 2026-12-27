// Display driver setup for the Cheap Yellow Display (ESP32-2432S028R).
//
// The board is sold with different panels. LovyanGFX's own board detection is not
// used, because it takes one of them for another board (Guition JC2432W328) and
// then drives the wrong backlight pin, which leaves the screen dark.
#pragma once
#include <LovyanGFX.hpp>

class CydDisplay : public lgfx::LGFX_Device {
 public:
  // Starts the display, whichever panel type is fitted.
  void begin();
  // Values of the ID registers 0xDA to 0xDC.
  uint32_t panelId() const { return panelId_; }

 private:
  template <typename Panel>
  void attach(Panel& panel, int rotation, bool invert);

  uint32_t panelId_ = 0;
  lgfx::Bus_SPI bus_;
  lgfx::Light_PWM light_;
  lgfx::Touch_XPT2046 touch_;
  lgfx::Panel_ILI9341 ili9341_;
  lgfx::Panel_ILI9341_2 ili9341v2_;
  lgfx::Panel_ST7789 st7789_;
};
