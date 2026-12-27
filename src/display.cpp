#include "display.h"

#include <Arduino.h>

namespace {

constexpr int PIN_SCLK = 14, PIN_MOSI = 13, PIN_MISO = 12, PIN_DC = 2, PIN_CS = 15;

// Sends a command and reads one byte, before the display driver is running.
uint8_t readRegister(uint8_t command) {
  auto pulse = [] {
    delayMicroseconds(2);
    digitalWrite(PIN_SCLK, HIGH);
    delayMicroseconds(2);
    digitalWrite(PIN_SCLK, LOW);
  };
  digitalWrite(PIN_CS, LOW);
  digitalWrite(PIN_DC, LOW);
  for (int i = 7; i >= 0; i--) {
    digitalWrite(PIN_MOSI, command >> i & 1);
    pulse();
  }
  digitalWrite(PIN_DC, HIGH);
  uint8_t value = 0;
  for (int i = 0; i < 8; i++) {
    delayMicroseconds(2);
    value = value << 1 | digitalRead(PIN_MISO);
    pulse();
  }
  digitalWrite(PIN_CS, HIGH);
  delayMicroseconds(20);
  return value;
}

uint32_t readPanelId() {
  for (const int pin : {PIN_CS, PIN_SCLK, PIN_MOSI, PIN_DC}) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, pin == PIN_CS);
  }
  pinMode(PIN_MISO, INPUT);
  // The panel has no reset line of its own. After a restart without power loss it
  // may still be in the middle of a transfer, so reset it by command.
  readRegister(0x00);
  readRegister(0x01);
  delay(150);
  uint32_t id = 0;
  for (int i = 0; i < 10; i++) {
    const uint32_t id1 = readRegister(0xDA), id2 = readRegister(0xDB), id3 = readRegister(0xDC);
    const uint32_t previous = id;
    id = id1 << 16 | id2 << 8 | id3;
    if (i && id == previous) break;
    delay(5);
  }
  return id;
}

}  // namespace

template <typename Panel>
void CydDisplay::attach(Panel& panel, int rotation, bool invert) {
  {
    auto cfg = bus_.config();
    cfg.spi_host = HSPI_HOST;
    cfg.spi_mode = 0;
    cfg.freq_write = 40000000;
    cfg.freq_read = 16000000;
    cfg.spi_3wire = false;
    cfg.use_lock = true;
    cfg.dma_channel = SPI_DMA_CH_AUTO;
    cfg.pin_sclk = PIN_SCLK;
    cfg.pin_mosi = PIN_MOSI;
    cfg.pin_miso = PIN_MISO;
    cfg.pin_dc = PIN_DC;
    bus_.config(cfg);
    panel.setBus(&bus_);
  }
  {
    auto cfg = panel.config();
    cfg.pin_cs = PIN_CS;
    cfg.pin_rst = -1;
    cfg.pin_busy = -1;
    cfg.offset_rotation = rotation;
    cfg.invert = invert;
    cfg.bus_shared = false;
    panel.config(cfg);
  }
  {
    auto cfg = light_.config();
    cfg.pin_bl = 21;
    cfg.pwm_channel = 7;
    light_.config(cfg);
    panel.setLight(&light_);
  }
  {
    auto cfg = touch_.config();
    cfg.x_min = 300;
    cfg.x_max = 3900;
    cfg.y_min = 3700;
    cfg.y_max = 200;
    cfg.pin_int = -1;
    cfg.bus_shared = false;
    cfg.spi_host = -1;  // Software SPI: the touch controller has its own pins.
    cfg.pin_sclk = 25;
    cfg.pin_mosi = 32;
    cfg.pin_miso = 39;
    cfg.pin_cs = 33;
    cfg.offset_rotation = rotation ^ 2;  // The touch layer is turned by 180 degrees.
    touch_.config(cfg);
    panel.setTouch(&touch_);
  }
  setPanel(&panel);
}

void CydDisplay::begin() {
  delay(150);  // Let the panel's supply settle after power-on.
  panelId_ = readPanelId();
  switch (panelId_ >> 8 & 0xFF) {  // The second byte is the most reliable one.
    case 0x85:
      attach(st7789_, 0, false);
      break;
    case 0x81:  // ILI9341 compatible, but scans in the other direction.
      attach(ili9341v2_, 4, true);  // Checked on a real device.
      break;
    default:  // A genuine ILI9341 reports 0.
      attach(ili9341_, 2, false);
      break;
  }
  init();
}
