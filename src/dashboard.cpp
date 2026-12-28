#include "dashboard.h"

#include "calendar.h"
#include "fonts.h"

namespace {

constexpr int TILE_W = 154, WIDE_W = 312, TILE_H = 114, GAP = 4, RADIUS = 9;

struct Color {
  uint8_t r, g, b;
  uint32_t rgb() const { return r << 16 | g << 8 | b; }
  uint16_t raw() const {  // RGB565 in the byte order of the display.
    return __builtin_bswap16((r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3);
  }
};

Color mix(const Color& a, const Color& b, float t) {
  t = constrain(t, 0.0f, 1.0f);
  auto f = [t](uint8_t x, uint8_t y) { return (uint8_t)(x + (y - x) * t + 0.5f); };
  return {f(a.r, b.r), f(a.g, b.g), f(a.b, b.b)};
}

constexpr Color BACKGROUND{8, 11, 18}, TILE{22, 29, 43};
constexpr Color TEXT{244, 247, 255}, SOFT{195, 204, 224}, MUTED{150, 162, 184};
constexpr Color GOOD{70, 214, 133}, WARN{250, 200, 60}, HOT{255, 84, 84};
constexpr Color CPU{53, 189, 240}, CPU_DIM{18, 58, 82};
constexpr Color GPU{70, 214, 133}, GPU_DIM{23, 67, 47};
constexpr Color RAM{167, 148, 255}, RAM_DIM{42, 39, 80};
constexpr Color DISK{240, 140, 200}, DISK_DIM{72, 38, 63};
constexpr Color DOWN{63, 214, 200}, DOWN_DIM{20, 72, 68};
constexpr Color UP{255, 159, 90}, UP_DIM{84, 51, 31};
constexpr Color INACTIVE{72, 83, 109};
constexpr int FULL_PERCENT = 90;

CydDisplay* lcd;
// One tile at a time is composed off screen, which avoids flicker.
LGFX_Sprite normalTile, wideTile;
LGFX_Sprite* tile = &normalTile;
int tileWidth = TILE_W;
lgfx::VLWfont fontTimer, fontClock, fontHuge, fontAddress, fontTitle, fontLarge, fontMedium, fontSmall;
lgfx::PointerWrapper dataTimer(FONT_TIMER, sizeof(FONT_TIMER)), dataClock(FONT_CLOCK, sizeof(FONT_CLOCK)),
    dataHuge(FONT_HUGE, sizeof(FONT_HUGE)), dataAddress(FONT_ADDRESS, sizeof(FONT_ADDRESS)),
    dataTitle(FONT_TITLE, sizeof(FONT_TITLE)), dataLarge(FONT_LARGE, sizeof(FONT_LARGE)),
    dataMedium(FONT_MEDIUM, sizeof(FONT_MEDIUM)), dataSmall(FONT_SMALL, sizeof(FONT_SMALL));

uint16_t* pixels() { return (uint16_t*)tile->getBuffer(); }

Color pixelAt(int x, int y) {
  const uint16_t c = __builtin_bswap16(pixels()[y * tileWidth + x]);
  return {(uint8_t)(c >> 8 & 0xF8), (uint8_t)(c >> 3 & 0xFC), (uint8_t)(c << 3)};
}

void blend(int x, int y, const Color& color, float alpha) {
  if (alpha <= 0 || x < 0 || y < 0 || x >= tileWidth || y >= TILE_H) return;
  pixels()[y * tileWidth + x] = (alpha >= 1 ? color : mix(pixelAt(x, y), color, alpha)).raw();
}

int text(const String& s, int x, int baseline, const lgfx::VLWfont& font, const Color& color,
         textdatum_t datum = textdatum_t::baseline_left) {
  tile->setFont(&font);
  tile->setTextDatum(datum);
  tile->setTextColor(tile->color888(color.r, color.g, color.b));
  return tile->drawString(s, x, baseline);
}

void beginTile(bool wide = false, const Color& color = TILE) {
  tile = wide ? &wideTile : &normalTile;
  tileWidth = wide ? WIDE_W : TILE_W;
  tile->fillScreen(tile->color888(color.r, color.g, color.b));
}

// Rounds the corners of whatever was drawn and shows the tile->
void showTile(int column, int row) {
  for (int y = 0; y < RADIUS; y++) {
    for (int x = 0; x < RADIUS; x++) {
      const float dx = RADIUS - x - 0.5f, dy = RADIUS - y - 0.5f;
      const float outside = sqrtf(dx * dx + dy * dy) - RADIUS + 0.5f;
      for (const int px : {x, tileWidth - 1 - x})
        for (const int py : {y, TILE_H - 1 - y}) blend(px, py, BACKGROUND, outside);
    }
  }
  tile->pushSprite(lcd, GAP + column * (TILE_W + GAP), GAP + row * (TILE_H + GAP));
}

void dot(float cx, float cy, float radius, const Color& color) {
  for (int y = cy - radius - 1; y <= cy + radius + 1; y++)
    for (int x = cx - radius - 1; x <= cx + radius + 1; x++)
      blend(x, y, color, radius + 0.5f - hypotf(x - cx, y - cy));
}

// Anti-aliased line with round ends.
void segment(float x0, float y0, float x1, float y1, float width, const Color& color) {
  const float dx = x1 - x0, dy = y1 - y0, half = width / 2;
  for (int y = min(y0, y1) - half - 1; y <= max(y0, y1) + half + 1; y++) {
    for (int x = min(x0, x1) - half - 1; x <= max(x0, x1) + half + 1; x++) {
      const float t = constrain(((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy), 0.0f, 1.0f);
      blend(x, y, color, half + 0.5f - hypotf(x - x0 - t * dx, y - y0 - t * dy));
    }
  }
}

// Ring gauge with rounded ends, starting at the top.
void ring(float cx, float cy, float radius, float width, int percent, const Color& color, const Color& dim) {
  const float half = width / 2, angle = constrain(percent, 0, 100) / 100.0f * 2 * PI;
  const float endX = cx + radius * sinf(angle), endY = cy - radius * cosf(angle);
  for (int y = cy - radius - half - 1; y <= cy + radius + half + 1; y++) {
    for (int x = cx - radius - half - 1; x <= cx + radius + half + 1; x++) {
      const float dx = x - cx, dy = y - cy;
      const float fromRing = fabsf(sqrtf(dx * dx + dy * dy) - radius);
      if (fromRing > half + 1) continue;
      blend(x, y, dim, half + 0.5f - fromRing);
      if (percent <= 0) continue;
      float a = atan2f(dx, -dy);
      if (a < 0) a += 2 * PI;
      const float distance =
          a <= angle ? fromRing : min(hypotf(x - endX, y - endY), hypotf(dx, y - (cy - radius)));
      blend(x, y, color, half + 0.5f - distance);
    }
  }
}

// Filled curve of the last minute along the bottom of the tile->
void curve(const uint8_t* history, const Color& color, const Color& dim) {
  constexpr float BOTTOM = TILE_H - 2, HEIGHT = 50, THICKNESS = 1.1f;
  auto heightAt = [&](float x) {
    const float pos = constrain(x, 0.0f, TILE_W - 1.0f) * (HISTORY - 1) / (TILE_W - 1);
    const int i = min((int)pos, HISTORY - 2);
    const float t = (1 - cosf((pos - i) * PI)) / 2;
    return BOTTOM - (history[i] + (history[i + 1] - history[i]) * t) * HEIGHT / 100;
  };
  for (int x = 0; x < TILE_W; x++) {
    const float left = heightAt(x - 0.5f), top = heightAt(x), right = heightAt(x + 0.5f);
    const float slope = right - left;
    // Keeps steep steps from shooting beyond the actual values.
    const float upper = min(left, right) - THICKNESS - 0.5f, lower = max(left, right) + THICKNESS + 0.5f;
    const float steepness = sqrtf(1 + slope * slope);
    for (int y = max(0, (int)upper); y < TILE_H; y++) {
      if (y > top) blend(x, y, dim, y - top);
      if (y >= upper && y <= lower) blend(x, y, color, THICKNESS + 0.5f - fabsf(y - top) / steepness);
    }
  }
}

Color temperatureColor(int value, int warm, int hot) {
  return value >= hot ? HOT : value >= warm ? WARN : GOOD;
}

String number(int value) { return value < 0 ? "--" : String(value); }

void drawLoad(int column, const char* name, const Load& load, const Color& color, const Color& dim, int warm,
              int hot) {
  beginTile();
  curve(load.history, color, dim);
  text(name, 11, 22, fontMedium, color);
  if (load.temperature >= 0) {
    const String label = String(load.temperature) + " °C";
    const int w = text(label, TILE_W - 11, 22, fontMedium, SOFT, textdatum_t::baseline_right);
    dot(TILE_W - 11 - w - 8, 17, 3, temperatureColor(load.temperature, warm, hot));
  }
  const int w = text(number(load.percent), 10, 64, fontHuge, load.busy() ? WARN : TEXT);
  text("%", 13 + w, 64, fontLarge, MUTED);
  showTile(column, 0);
}

void drawRam(const Status& s) {
  const int percent = s.ramTotal > 0 ? lroundf(s.ramUsed * 100 / s.ramTotal) : NO_VALUE;
  const bool full = percent >= FULL_PERCENT;
  beginTile();
  text("RAM", 11, 22, fontMedium, RAM);
  ring(48, 67, 32, 9, percent, full ? WARN : RAM, RAM_DIM);
  text(number(percent) + "%", 48, 74, fontLarge, TEXT, textdatum_t::baseline_center);
  text(String(s.ramUsed, 1), 96, 66, fontLarge, TEXT);
  text("of " + String(lroundf(s.ramTotal)) + " GB", 96, 82, fontSmall, MUTED);
  showTile(0, 1);
}

void drawDisks(const Status& s) {
  beginTile();
  text("Disk", 11, 22, fontMedium, DISK);
  for (int i = 0; i < s.diskCount; i++) {
    const Disk& d = s.disks[i];
    const int x = s.diskCount == 1 ? TILE_W / 2 : 41 + i * 73;
    ring(x, 54, 23, 7, d.percent, d.percent >= FULL_PERCENT ? WARN : DISK, DISK_DIM);
    text(number(d.percent) + "%", x, 59, fontMedium, TEXT, textdatum_t::baseline_center);
    text(d.name, x, 93, fontSmall, MUTED, textdatum_t::baseline_center);
    if (d.temperature < 0) continue;
    const int w = text(String(d.temperature) + " °C", x + 5, 108, fontSmall, SOFT, textdatum_t::baseline_center);
    dot(x + 5 - w / 2 - 7, 104, 2.5f, temperatureColor(d.temperature, 60, 70));
  }
  showTile(1, 1);
}

// Splits an amount of bytes into a short number and its unit.
void formatBytes(uint64_t bytes, String& value, String& unit) {
  static const char* const UNITS[] = {"KB", "MB", "GB", "TB"};
  float amount = bytes / 1000.0f;
  int i = 0;
  while (amount >= 999.5f && i < 3) {
    amount /= 1000;
    i++;
  }
  value = String(amount, i > 0 && amount < 99.95f ? 1 : 0);
  unit = UNITS[i];
}

void drawTraffic(int column, bool download, const Network& n) {
  const Color &color = download ? DOWN : UP, &dim = download ? DOWN_DIM : UP_DIM;
  const uint32_t* history = download ? n.downHistory : n.upHistory;
  // The curve is scaled to the peak of the last minute, but idle noise stays flat.
  uint32_t peak = 20 * 1000;
  for (int i = 0; i < HISTORY; i++) peak = max(peak, history[i]);
  uint8_t scaled[HISTORY];
  for (int i = 0; i < HISTORY; i++) scaled[i] = (uint64_t)history[i] * 84 / peak;

  beginTile();
  curve(scaled, color, dim);
  const int tip = download ? 22 : 11, side = download ? 17 : 16;
  segment(16, 11, 16, 22, 2, color);
  segment(11.5f, side, 16, tip, 2, color);
  segment(20.5f, side, 16, tip, 2, color);
  text(download ? "Download" : "Upload", 28, 22, fontMedium, color);
  String value = "--", unit = "KB";
  if (n.online) formatBytes(download ? n.down : n.up, value, unit);
  const int w = text(value, 10, 64, fontHuge, TEXT);
  text(unit + "/s", 13 + w, 64, fontMedium, MUTED);
  showTile(column, 0);
}

void drawAddress(const Network& n) {
  beginTile(true);
  text("IP address", 11, 22, fontMedium, SOFT);
  const int w = text(n.online ? n.interface : String("no network"), WIDE_W - 11, 22, fontMedium, SOFT,
                     textdatum_t::baseline_right);
  dot(WIDE_W - 11 - w - 8, 17, 3, n.online ? GOOD : HOT);
  const String address = !n.online ? "Offline" : n.address.isEmpty() ? "--" : n.address;
  text(address, WIDE_W / 2, 63, fontAddress, n.online ? TEXT : MUTED, textdatum_t::baseline_center);
  if (n.online) {
    String value, unit;
    text("Since boot", 11, 92, fontSmall, MUTED);
    formatBytes(n.received, value, unit);
    text("Received " + value + " " + unit, WIDE_W / 2, 92, fontSmall, MUTED, textdatum_t::baseline_center);
    formatBytes(n.sent, value, unit);
    text("Sent " + value + " " + unit, WIDE_W - 11, 92, fontSmall, MUTED, textdatum_t::baseline_right);
  }
  showTile(0, 1);
}

constexpr int TITLE_X = 11, TITLE_GAP = 60, COVER_POS = (TILE_H - Cover::SIZE) / 2;
constexpr uint32_t SCROLL_PAUSE_MS = 2500;
constexpr float SCROLL_SPEED = 0.03f;  // Pixels per millisecond

String scrollTitle;
int scrollWidth = 0;
uint32_t scrollStart = 0;

String formatTime(int seconds) {
  char text[16];
  if (seconds >= 3600) snprintf(text, sizeof(text), "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
  else snprintf(text, sizeof(text), "%d:%02d", seconds / 60, seconds % 60);
  return text;
}

// Shortens a text that is too wide.
String fitted(String s, const lgfx::VLWfont& font, int width) {
  tile->setFont(&font);
  if (tile->textWidth(s) <= width) return s;
  while (!s.isEmpty() && tile->textWidth(s + "…") > width) {
    int end = s.length() - 1;
    while (end > 0 && (s[end] & 0xC0) == 0x80) end--;  // Keeps UTF-8 characters whole.
    s.remove(end);
  }
  return s + "…";
}

int titleX(const Cover& cover) { return cover.complete() ? COVER_POS + Cover::SIZE + 11 : TITLE_X; }
int titleWidth(const Cover& cover) { return WIDE_W - TITLE_X - titleX(cover); }

void drawCover(const Cover& cover) {
  constexpr int SIZE = Cover::SIZE, CORNER = 6;
  for (int y = 0; y < SIZE; y++)
    memcpy(pixels() + (COVER_POS + y) * tileWidth + COVER_POS, cover.pixels + y * SIZE, SIZE * 2);
  for (int y = 0; y < CORNER; y++) {
    for (int x = 0; x < CORNER; x++) {
      const float outside = hypotf(CORNER - x - 0.5f, CORNER - y - 0.5f) - CORNER + 0.5f;
      for (const int px : {x, SIZE - 1 - x})
        for (const int py : {y, SIZE - 1 - y}) blend(COVER_POS + px, COVER_POS + py, TILE, outside);
    }
  }
}

void drawTitle(const Media& m, const Cover& cover) {
  const bool picture = m.available && cover.complete();
  const int left = picture ? titleX(cover) : TITLE_X, width = WIDE_W - TITLE_X - left;
  if (m.title != scrollTitle) {
    scrollTitle = m.title;
    scrollStart = millis();
    tile->setFont(&fontTitle);
    scrollWidth = tile->textWidth(m.title);
  }
  beginTile(true);
  const Color& accent = m.playing ? RAM : INACTIVE;
  segment(left + 5.5f, 17, left + 5.5f, 21, 3, accent);
  segment(left + 10.5f, 13, left + 10.5f, 21, 3, accent);
  segment(left + 15.5f, 18, left + 15.5f, 21, 3, accent);
  const String state = !m.available ? "Media" : !m.playing ? "Paused" : picture ? m.player : String("Now playing");
  text(fitted(state, fontMedium, width - 24), left + 24, 22, fontMedium, m.playing ? RAM : SOFT);
  // Next to a picture there is no room for both.
  if (picture) drawCover(cover);
  else text(m.player, WIDE_W - 11, 22, fontSmall, MUTED, textdatum_t::baseline_right);
  if (!m.available) {
    text("Nothing playing", WIDE_W / 2, 64, fontLarge, MUTED, textdatum_t::baseline_center);
    showTile(0, 0);
    return;
  }

  tile->setClipRect(left, 30, width, 48);
  if (scrollWidth <= width) {
    text(m.title, left, 65, fontTitle, TEXT);
  } else {
    // The title moves out to the left and comes back in from the right.
    const float distance = scrollWidth + TITLE_GAP;
    const uint32_t cycle = SCROLL_PAUSE_MS + distance / SCROLL_SPEED, t = (millis() - scrollStart) % cycle;
    const int offset = t < SCROLL_PAUSE_MS ? 0 : (t - SCROLL_PAUSE_MS) * SCROLL_SPEED;
    text(m.title, left - offset, 65, fontTitle, TEXT);
    text(m.title, left - offset + scrollWidth + TITLE_GAP, 65, fontTitle, TEXT);
  }
  tile->clearClipRect();
  text(fitted(m.artist, fontLarge, width), left, 96, fontLarge, SOFT);
  showTile(0, 0);
}

void roundedBox(int x0, int y0, int w, int h, float radius, const Color& color) {
  for (int y = max(0, -y0); y < min(h, TILE_H - y0); y++) {
    for (int x = 0; x < w; x++) {
      const float dx = max(0.0f, fabsf(x + 0.5f - w / 2.0f) - (w / 2.0f - radius));
      const float dy = max(0.0f, fabsf(y + 0.5f - h / 2.0f) - (h / 2.0f - radius));
      blend(x0 + x, y0 + y, color, radius + 0.5f - sqrtf(dx * dx + dy * dy));
    }
  }
}

// Remaining time and progress; streams without a known length show the time played so far.
void drawProgress(const Media& m) {
  beginTile(true);
  if (!m.available) {
    text("-:--", WIDE_W / 2, 78, fontTimer, INACTIVE, textdatum_t::baseline_center);
    showTile(0, 1);
    return;
  }
  const bool known = m.length > 0;
  const int position = known ? constrain(m.position, 0, m.length) : m.position;
  const int seconds = known ? m.length - position : position;
  const bool hours = seconds >= 3600;
  const int baseline = known ? 62 : 78;
  const int w = text(formatTime(seconds), 9, baseline, hours ? fontHuge : fontTimer, TEXT);
  if (!hours || !known) text(known ? "left" : "played", 14 + w, baseline, fontMedium, MUTED);
  if (known) {
    const Color& accent = m.playing ? RAM : INACTIVE;
    const int unit = text("%", WIDE_W - 11, baseline, fontLarge, MUTED, textdatum_t::baseline_right);
    text(String((int)(100LL * position / m.length)), WIDE_W - 14 - unit, baseline, fontHuge, m.playing ? RAM : SOFT,
         textdatum_t::baseline_right);
    const float left = 15, right = WIDE_W - 15, y = 82, x = left + (right - left) * position / m.length;
    segment(left, y, right, y, 8, RAM_DIM);
    if (x > left) segment(left, y, x, y, 8, accent);
    dot(x, y, 6, TEXT);
    text(formatTime(position), 11, 105, fontSmall, MUTED);
    text(formatTime(m.length), WIDE_W - 11, 105, fontSmall, MUTED, textdatum_t::baseline_right);
  }
  showTile(0, 1);
}

void drawPrograms(int row, const char* name, const String& total, const Programs& programs, bool memory,
                  const Color& color, const Color& dim) {
  constexpr int BAR_X = 178, BAR_W = 60, BAR_H = 7;
  beginTile(true);
  text(name, 11, 22, fontMedium, color);
  text(total, WIDE_W - 11, 22, fontSmall, MUTED, textdatum_t::baseline_right);
  for (int i = 0; i < programs.count; i++) {
    const Programs::Program& p = programs.list[i];
    const int y = 44 + i * 20;
    text(fitted(p.name, fontMedium, BAR_X - 11 - 6), 11, y, fontMedium, TEXT);
    // The bars are relative to the highest value.
    const float share = constrain(p.value / programs.list[0].value, 0.0f, 1.0f);
    roundedBox(BAR_X, y - 9, BAR_W, BAR_H, BAR_H / 2.0f, dim);
    roundedBox(BAR_X, y - 9, max(BAR_H, (int)lroundf(BAR_W * share)), BAR_H, BAR_H / 2.0f, color);
    String value;
    if (!memory) value = p.value < 1 ? "<1%" : String(lroundf(p.value)) + "%";
    else if (p.value < 0.5f) value = String(lroundf(p.value * 1024)) + " MB";
    else value = String(p.value, 1) + " GB";
    text(value, WIDE_W - 11, y, fontMedium, SOFT, textdatum_t::baseline_right);
  }
  showTile(0, row);
}

// Tenths of a second are shown up to an hour.
String formatDuration(uint32_t ms) {
  const uint32_t tenths = ms / 100, seconds = tenths / 10;
  if (seconds >= 3600) return formatTime(seconds);
  return formatTime(seconds) + "." + tenths % 10;
}

uint32_t shownTenths = 0;

void drawTimer(const Timer& t) {
  const uint32_t elapsed = t.elapsed();
  shownTenths = elapsed / 100;
  beginTile(true);
  dot(15, 16, 4, t.running ? GOOD : INACTIVE);
  text(t.running ? "Running" : "Stopped", 26, 21, fontMedium, t.running ? GOOD : SOFT);
  text("Ctrl + Mute", WIDE_W - 11, 21, fontSmall, MUTED, textdatum_t::baseline_right);
  text(formatDuration(elapsed), WIDE_W / 2, 88, fontTimer, TEXT, textdatum_t::baseline_center);
  showTile(0, 0);
}

void drawRuns(const Timer& t) {
  beginTile(true);
  text("Last runs", 11, 21, fontMedium, DOWN);
  if (t.runCount == 0) text("No runs yet", WIDE_W / 2, 68, fontMedium, MUTED, textdatum_t::baseline_center);
  else text("average " + formatDuration(t.average), WIDE_W - 11, 21, fontSmall, MUTED, textdatum_t::baseline_right);
  for (int i = 0; i < t.runCount; i++) {
    const int x = i % 2 ? 158 : 7, y = 31 + i / 2 * 39;
    roundedBox(x, y, 147, 34, 6, i == 0 ? DOWN_DIM : mix(TILE, INACTIVE, 0.2f));
    text(formatDuration(t.runs[i].ms), x + 9, y + 24, fontLarge, TEXT);
    text(t.runs[i].end, x + 138, y + 23, fontSmall, MUTED, textdatum_t::baseline_right);
  }
  showTile(0, 1);
}

constexpr int DURATION_X = 7, DURATION_Y = 31, DURATION_W = 70, DURATION_H = 34;
constexpr int DURATION_STEP_X = 76, DURATION_STEP_Y = 39, DURATION_COLUMNS = 4;
int32_t shownCountdown = 0;

// Blinks for some seconds after the alarm and stays lit afterwards.
bool isLit(const Countdown& c) { return c.expired() && (-c.left() >= ALARM_MS || -c.left() / 250 % 2 == 0); }

// Whole seconds: the time left is rounded up, so that the alarm comes exactly at zero.
int32_t shownSeconds(const Countdown& c) {
  const int32_t left = c.left();
  return c.expired() ? min(-left / 1000, (int32_t)3599) : (left + 999) / 1000;
}

// Changes whenever the time has to be drawn again.
int32_t countdownView(const Countdown& c) {
  return shownSeconds(c) * 8 + isLit(c) * 4 + c.expired() * 2 + c.choosing();
}

void drawCountdown(const Countdown& c) {
  constexpr Color DARK{43, 22, 8};
  shownCountdown = countdownView(c);
  const bool expired = c.expired(), lit = isLit(c), choosing = c.choosing() && !expired;
  const bool paused = !c.running && c.left() < c.total();
  const Color color = lit ? DARK : expired || choosing ? UP : c.running ? GOOD : SOFT;
  String hint = "Ctrl + Mute";
  if (choosing) hint = "Press again: " + String(c.minutes[(c.selected + 1) % max(1, c.durationCount)]) + " min";
  else if (c.running && !expired) hint = "ends " + c.end;
  else if (paused) hint = "of " + String(c.minutes[c.selected]) + " min";

  beginTile(true, lit ? UP : TILE);
  dot(15, 16, 4, c.running ? color : INACTIVE);
  text(expired ? "Time's up" : choosing ? "Started" : c.running ? "Running" : paused ? "Paused" : "Ready", 26, 21,
       fontMedium, color);
  text(hint, WIDE_W - 11, 21, fontSmall, lit ? DARK : MUTED, textdatum_t::baseline_right);
  const Color& digits = lit ? DARK : TEXT;
  const int width = text(formatTime(shownSeconds(c)), WIDE_W / 2 + (expired ? 18 : 0), 80, fontTimer, digits,
                         textdatum_t::baseline_center);
  if (expired) {  // The font has no plus sign.
    const float x = WIDE_W / 2 + 18 - width / 2 - 22, y = 57;
    segment(x - 11, y, x + 11, y, 5, digits);
    segment(x, y - 11, x, y + 11, 5, digits);
  } else {
    const float left = 15, right = WIDE_W - 15, y = 99;
    const float x = left + (right - left) * constrain((float)c.left() / max((int32_t)1, c.total()), 0.0f, 1.0f);
    segment(left, y, right, y, 8, UP_DIM);
    if (x > left) segment(left, y, x, y, 8, c.running ? UP : INACTIVE);
  }
  showTile(0, 0);
}

void drawDurations(const Countdown& c) {
  beginTile(true);
  text("Duration", 11, 21, fontMedium, UP);
  text("minutes", WIDE_W - 11, 21, fontSmall, MUTED, textdatum_t::baseline_right);
  for (int i = 0; i < c.durationCount; i++) {
    const int x = DURATION_X + i % DURATION_COLUMNS * DURATION_STEP_X;
    const int y = DURATION_Y + i / DURATION_COLUMNS * DURATION_STEP_Y;
    const bool selected = i == c.selected;
    roundedBox(x, y, DURATION_W, DURATION_H, 6, selected ? UP_DIM : mix(TILE, INACTIVE, 0.2f));
    text(String(c.minutes[i]), x + DURATION_W / 2, y + 24, fontLarge, selected ? UP : TEXT,
         textdatum_t::baseline_center);
  }
  showTile(0, 1);
}

String formatUptime(int minutes) {
  char text[16];
  if (minutes < 24 * 60) snprintf(text, sizeof(text), "%d h %02d", minutes / 60, minutes % 60);
  else snprintf(text, sizeof(text), "%d d %d h", minutes / (24 * 60), minutes / 60 % 24);
  return text;
}

void drawMonth(const Clock& c, int top) {
  static const char* const DAYS[] = {"Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"};
  static const char* const MONTHS[] = {"January", "February", "March", "April", "May", "June", "July",
                                       "August", "September", "October", "November", "December"};
  constexpr float LEFT = 17, STEP = 23.6f, FIRST = 52, LAST = 222;
  roundedBox(0, GAP - top, 200, 232, RADIUS, TILE);
  text(String(MONTHS[c.month - 1]) + " " + c.year, 11, 25 - top, fontMedium, CPU);
  text("W", LEFT, FIRST - top, fontSmall, RAM, textdatum_t::baseline_center);
  for (int i = 0; i < 7; i++)
    text(DAYS[i], LEFT + STEP * (i + 1), FIRST - top, fontSmall, i > 4 ? DISK : MUTED, textdatum_t::baseline_center);

  const int lead = weekday(c.year, c.month, 1), days = daysInMonth(c.year, c.month);
  const int rows = (lead + days + 6) / 7;
  for (int row = 0; row < rows; row++) {
    const int y = FIRST + (LAST - FIRST) * (row + 1) / rows - top;
    const int monday = max(1, row * 7 - lead + 1);  // First day of this row that is in the month
    text(String(weekNumber(c.year, c.month, monday)), LEFT, y, fontSmall, mix(TILE, RAM, 0.75f),
         textdatum_t::baseline_center);
    for (int i = 0; i < 7; i++) {
      const int day = row * 7 + i - lead + 1;
      if (day < 1 || day > days) continue;
      const int x = lroundf(LEFT + STEP * (i + 1));
      const bool today = day == c.day;
      if (today) roundedBox(x - 11, y - 16, 23, 21, 6, CPU);
      text(String(day), x, y, fontMedium, today ? BACKGROUND : i > 4 ? mix(TEXT, DISK, 0.6f) : TEXT,
           textdatum_t::baseline_center);
    }
  }
}

void drawCalendar(const Clock& c) {
  static const char* const DAYS[] = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"};
  static const char* const MONTHS[] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
  constexpr auto CENTER = textdatum_t::baseline_center;
  constexpr int X = 204, MIDDLE = 258;
  tile = &wideTile;
  tileWidth = WIDE_W;
  // These tiles are higher than the sprite, so the page is composed in strips.
  for (int top = 0; top < 240; top += TILE_H) {
    tile->fillScreen(tile->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b));
    roundedBox(X, 4 - top, 108, 74, RADIUS, TILE);
    roundedBox(X, 82 - top, 108, 75, RADIUS, TILE);
    roundedBox(X, 161 - top, 108, 75, RADIUS, TILE);
    if (c.time.isEmpty()) {
      roundedBox(0, GAP - top, 200, 232, RADIUS, TILE);
    } else {
      drawMonth(c, top);
      text(c.time, MIDDLE, 54 - top, fontClock, TEXT, CENTER);
      text(DAYS[weekday(c.year, c.month, c.day)], MIDDLE, 102 - top, fontMedium, DISK, CENTER);
      text(String(c.day) + " " + MONTHS[c.month - 1], MIDDLE, 128 - top, fontLarge, TEXT, CENTER);
      text("Week " + String(weekNumber(c.year, c.month, c.day)), MIDDLE, 147 - top, fontSmall, MUTED, CENTER);
      text("Uptime", MIDDLE, 181 - top, fontMedium, GPU, CENTER);
      text(formatUptime(c.uptime), MIDDLE, 207 - top, fontLarge, TEXT, CENTER);
      text("since " + c.since, MIDDLE, 226 - top, fontSmall, MUTED, CENTER);
    }
    tile->pushSprite(lcd, GAP, top);
  }
}

}  // namespace

void dashboardBegin(CydDisplay& display) {
  lcd = &display;
  wideTile.setColorDepth(16);
  normalTile.setColorDepth(16);
  if (!wideTile.createSprite(WIDE_W, TILE_H) || !normalTile.createSprite(TILE_W, TILE_H))
    log_e("Not enough memory for the tiles");
  fontTimer.loadFont(&dataTimer);
  fontClock.loadFont(&dataClock);
  fontHuge.loadFont(&dataHuge);
  fontAddress.loadFont(&dataAddress);
  fontTitle.loadFont(&dataTitle);
  fontLarge.loadFont(&dataLarge);
  fontMedium.loadFont(&dataMedium);
  fontSmall.loadFont(&dataSmall);
}

bool dashboardIsStopwatchAt(int y) { return y < GAP + TILE_H + GAP; }

int dashboardCountdownAt(const Countdown& c, int x, int y) {
  if (dashboardIsStopwatchAt(y)) return TAP_TIME;
  x -= GAP + DURATION_X;
  y -= GAP + TILE_H + GAP + DURATION_Y;
  if (x < 0 || y < 0 || x >= DURATION_COLUMNS * DURATION_STEP_X) return TAP_NOTHING;
  const int index = y / DURATION_STEP_Y * DURATION_COLUMNS + x / DURATION_STEP_X;
  return index < c.durationCount ? index : TAP_NOTHING;
}

void dashboardAnimate(const Status& s, Page page) {
  if (page == Page::Media && s.media.available && scrollWidth > titleWidth(s.cover) && millis() - scrollStart > SCROLL_PAUSE_MS)
    drawTitle(s.media, s.cover);
  if (page == Page::Stopwatch && s.timer.elapsed() / 100 != shownTenths) drawTimer(s.timer);
  if (page == Page::Countdown && countdownView(s.countdown) != shownCountdown) drawCountdown(s.countdown);
}

void dashboardDraw(const Status& s, Page page) {
  if (page == Page::Calendar) {
    drawCalendar(s.clock);
    return;
  }
  // The gaps between the tiles are covered by other pages.
  lcd->fillRect(GAP, GAP + TILE_H, WIDE_W, GAP, lcd->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b));
  if (page == Page::Processes) {
    drawPrograms(0, "CPU", number(s.cpu.percent) + "% total", s.cpuPrograms, false, CPU, CPU_DIM);
    drawPrograms(1, "RAM", String(s.ramUsed, 1) + " of " + String(lroundf(s.ramTotal)) + " GB", s.ramPrograms, true,
                 RAM, RAM_DIM);
    return;
  }
  if (page == Page::GpuProcesses) {
    drawPrograms(0, "GPU", number(s.gpu.percent) + "% total", s.gpuPrograms, false, GPU, GPU_DIM);
    const String total = String(s.vramUsed, 1) + " of " + String(lroundf(s.vramTotal)) + " GB";
    drawPrograms(1, "VRAM", s.vramTotal > 0 ? total : String("--"), s.vramPrograms, true, RAM, RAM_DIM);
    return;
  }
  if (page == Page::Media) {
    drawTitle(s.media, s.cover);
    drawProgress(s.media);
    return;
  }
  if (page == Page::Stopwatch) {
    drawTimer(s.timer);
    drawRuns(s.timer);
    return;
  }
  if (page == Page::Countdown) {
    drawCountdown(s.countdown);
    drawDurations(s.countdown);
    return;
  }
  lcd->fillRect(GAP + TILE_W, GAP, GAP, TILE_H, lcd->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b));
  if (page == Page::Network) {
    drawTraffic(0, true, s.network);
    drawTraffic(1, false, s.network);
    drawAddress(s.network);
    return;
  }
  lcd->fillRect(GAP + TILE_W, GAP + TILE_H + GAP, GAP, TILE_H,
                lcd->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b));
  drawLoad(0, "CPU", s.cpu, CPU, CPU_DIM, 75, 90);
  drawLoad(1, "GPU", s.gpu, GPU, GPU_DIM, 75, 85);
  drawRam(s);
  drawDisks(s);
}

void dashboardWaiting() {
  const uint32_t background = lcd->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b);
  lcd->fillScreen(background);
  lcd->setTextDatum(textdatum_t::baseline_center);
  lcd->setFont(&fontLarge);
  lcd->setTextColor(lcd->color888(TEXT.r, TEXT.g, TEXT.b), background);
  lcd->drawString("Waiting for PC", 160, 180);
  dashboardAnimateWaiting(0);
}

void dashboardAnimateWaiting(uint32_t ms) {
  constexpr Color COLORS[] = {CPU, DOWN, GPU, RAM, DISK};
  constexpr float WIDTH = 12, SPACING = 19, HEIGHT = 60, PERIOD_MS = 1100, DELAY = 0.11f;
  tile = &normalTile;
  tileWidth = TILE_W;
  tile->fillScreen(tile->color888(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b));
  const float phase = fmodf(ms, PERIOD_MS) / PERIOD_MS;
  for (int i = 0; i < 5; i++) {
    const float swing = 0.5f - 0.5f * cosf(2 * PI * (phase - i * DELAY));
    const float half = HEIGHT * (0.25f + 0.75f * swing) / 2 - WIDTH / 2;  // Without the round ends
    const float x = TILE_W / 2.0f + (i - 2) * SPACING, y = TILE_H / 2.0f;
    segment(x, y - half, x, y + half, WIDTH, COLORS[i]);
  }
  tile->pushSprite(lcd, (320 - TILE_W) / 2, 96 - TILE_H / 2);
}
