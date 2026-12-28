#include <Arduino.h>
#include <Preferences.h>

#include "dashboard.h"
#include "display.h"
#include "status.h"

namespace {

constexpr uint32_t BAUD = 921600;
constexpr char GREETING[] = "cyd-pc-status 1";  // Lets the PC recognise this device.
constexpr uint32_t LOST_MS = 5 * 1000;          // No data: show a message.
constexpr uint32_t FRAME_MS = 25;                // Animation while waiting.
constexpr uint32_t SCROLL_FRAME_MS = 50;         // Long titles, the stopwatch and the timer.
constexpr uint32_t PROCESSES_MS = 2000;         // Interval of the process list.
constexpr uint32_t SLEEP_MS = 60 * 1000;        // Still nothing: switch the backlight off.

constexpr uint32_t SAVE_PAGE_MS = 2000;         // Paging through writes to the flash only once.

constexpr int SPEAKER_PIN = 26;                 // Amplifier of the speaker connector
constexpr const char* PAGE_NAMES[PAGE_COUNT] = {"hardware", "processes", "gpu", "network",
                                                "media", "stopwatch", "countdown", "calendar"};

enum class Screen { Waiting, Dashboard, Asleep };

CydDisplay lcd;
Status status;
Screen screen = Screen::Waiting;
Preferences preferences;
Page page = Page::Hardware;
Page savedPage = Page::Hardware;
uint32_t lastData = 0;
uint32_t waitingSince = 0;
uint32_t lastRequest = 0;
uint32_t lastCover = 0;
int brightness = 100;

void setBrightness(int percent) { lcd.setBrightness(percent * 255 / 100); }

void showWaiting() {
  dashboardWaiting();
  waitingSince = millis();
  setBrightness(brightness);
  screen = Screen::Waiting;
}

bool showsProcesses() { return page == Page::Processes || page == Page::GpuProcesses; }

// The PC measures the processes only on request, because that takes some effort.
void requestProcesses() {
  Serial.println(page == Page::GpuProcesses ? "gpu processes" : "processes");
  lastRequest = millis();
}

// The PC needs to know what its shortcut controls.
void reportPage() { Serial.printf("page %s\n", PAGE_NAMES[(int)page]); }

// Stored by name, so that it stays valid when pages are added or moved.
void loadPage() {
  preferences.begin("cyd", false);
  const String name = preferences.isKey("page") ? preferences.getString("page") : String();
  for (int i = 0; i < PAGE_COUNT; i++)
    if (name == PAGE_NAMES[i]) page = savedPage = (Page)i;
}

// Saves the page once it has been shown for a moment.
void savePage() {
  static Page lastPage = page;
  static uint32_t changed = 0;
  if (page != lastPage) {
    lastPage = page;
    changed = millis();
  }
  if (page == savedPage || millis() - changed < SAVE_PAGE_MS) return;
  savedPage = page;  // Even if it fails, to not retry in every loop.
  preferences.putString("page", PAGE_NAMES[(int)page]);
}

void showPage(Page newPage) {
  page = newPage;
  reportPage();
  if (screen == Screen::Dashboard) dashboardDraw(status, page);
}

// Sounds when the time runs out, even if the PC is suspended by then.
void updateAlarm() {
  constexpr int32_t SLOT_MS = 125;
  static bool counting = false, ringing = false;
  static int32_t lastSlot = -1;
  const Countdown& c = status.countdown;
  if (!c.expired()) {
    counting = c.running;
    ringing = false;
    return;
  }
  if (counting) {  // Not if it was already over when the PC reported it.
    counting = false;
    ringing = true;
    lastSlot = -1;
    showPage(Page::Countdown);
  }
  const int32_t since = -c.left(), slot = since / SLOT_MS;
  if (since >= ALARM_MS) ringing = false;
  if (!ringing || slot == lastSlot) return;
  lastSlot = slot;
  // Three short beeps per second.
  if (slot % 8 < 6 && slot % 2 == 0) tone(SPEAKER_PIN, 2400, 90);
}

void switchPage(int step) {
  if (screen != Screen::Dashboard) return;
  page = (Page)(((int)page + step + PAGE_COUNT) % PAGE_COUNT);
  reportPage();
  if (showsProcesses()) {
    // Outdated
    status.cpuPrograms.count = status.ramPrograms.count = status.gpuPrograms.count = status.vramPrograms.count = 0;
    requestProcesses();
  }
  dashboardDraw(status, page);
}

// Taps switch the page, except on the time of the stopwatch and on the page of the timer.
void handleTap(int x, int y) {
  if (screen != Screen::Dashboard) return;
  if (page == Page::Stopwatch && dashboardIsStopwatchAt(y)) {
    Serial.println("timer toggle");  // The PC answers with the new state.
    return;
  }
  if (page == Page::Countdown) {
    const int hit = dashboardCountdownAt(status.countdown, x, y);
    if (hit == TAP_TIME) Serial.println("countdown toggle");
    else if (hit != TAP_NOTHING) Serial.printf("countdown start %d\n", hit);
    return;
  }
  switchPage(1);
}

// Reports each touch once, when the finger goes down.
bool tapped(int32_t& x, int32_t& y) {
  static bool down = false;
  static int changed = 0;  // Consecutive samples that differ from the known state.
  static uint32_t lastSample = 0;
  if (millis() - lastSample < 15) return false;
  lastSample = millis();
  const bool touched = lcd.getTouch(&x, &y);
  changed = touched == down ? 0 : changed + 1;
  if (changed < 3) return false;
  changed = 0;
  down = touched;
  return touched;
}

#ifdef UI_DEBUG
void sendScreenshot() {
  static uint16_t row[320];
  Serial.printf("\nSCREENSHOT\n");
  for (int y = 0; y < 240; y++) {
    lcd.readRect(0, y, 320, 1, (lgfx::swap565_t*)row);
    Serial.write((uint8_t*)row, sizeof(row));
  }
}
#endif

void handleLine(const char* line) {
  if (!strcmp(line, "?")) {
    Serial.println(GREETING);
    return;
  }
#ifdef UI_DEBUG
  int tapX, tapY;
  if (sscanf(line, "t %d %d", &tapX, &tapY) == 2) {
    handleTap(tapX, tapY);
    return;
  }
  if (!strcmp(line, "s")) {
    sendScreenshot();
    return;
  }
#endif
  if (!strcmp(line, "next") || !strcmp(line, "prev")) {
    switchPage(line[0] == 'n' ? 1 : -1);
    return;
  }
  if (!strcmp(line, "show stopwatch")) {
    showPage(Page::Stopwatch);
    return;
  }
  if (!strcmp(line, "show countdown")) {
    if (page != Page::Countdown) showPage(Page::Countdown);
    return;
  }
  if (!strcmp(line, "page?")) {
    reportPage();
    return;
  }
  if (!strncmp(line, "cover", 5)) {
    lastCover = millis();
    if (status.cover.receive(line) && screen == Screen::Dashboard && page == Page::Media) dashboardDraw(status, page);
    return;
  }
  const Update update = status.parse(line);
  if (update == Update::None) return;
  if (update != Update::Values) {
    const Page changed = update == Update::Media ? Page::Media
                         : update == Update::Timer ? Page::Stopwatch
                         : update == Update::Countdown ? Page::Countdown
                         : update == Update::Programs ? Page::Processes
                         : update == Update::GpuPrograms ? Page::GpuProcesses : Page::Calendar;
    if (screen == Screen::Dashboard && page == changed) dashboardDraw(status, page);
    return;
  }
  lastData = millis();
  if (screen != Screen::Dashboard) lcd.fillScreen(lcd.color888(8, 11, 18));
  // The other pages have their own updates.
  const bool showsValues = page == Page::Hardware || page == Page::Network;
  if (showsValues || screen != Screen::Dashboard) dashboardDraw(status, page);
  if (screen != Screen::Dashboard || brightness != status.brightness) {
    brightness = status.brightness;
    setBrightness(brightness);
  }
  screen = Screen::Dashboard;
}

}  // namespace

void setup() {
  Serial.setRxBufferSize(8192);  // Holds what arrives while a page is drawn.
  Serial.begin(BAUD);
  lcd.begin();
  lcd.setRotation(1);
  // Switch off the RGB LED on the back (active low).
  for (const int pin : {4, 16, 17}) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, HIGH);
  }
  pinMode(SPEAKER_PIN, OUTPUT);  // Silent
  digitalWrite(SPEAKER_PIN, LOW);
  dashboardBegin(lcd);
  loadPage();
  showWaiting();
  Serial.println();
  Serial.println(GREETING);
}

void loop() {
  static char line[1024];
  static size_t length = 0;
  // Reading single bytes is too slow for pictures.
  static uint8_t block[512];
  while (const int available = Serial.available()) {
    const size_t count = Serial.read(block, min((size_t)available, sizeof(block)));
    for (size_t i = 0; i < count; i++) {
      const char c = block[i];
      if (c == '\n') {
        // An overlong line is incomplete, so skip it.
        line[min(length, sizeof(line) - 1)] = 0;
        if (length < sizeof(line)) handleLine(line);
        length = 0;
      } else if (length < sizeof(line) - 1) {
        line[length++] = c;
      } else {
        length = sizeof(line);
      }
    }
  }
  updateAlarm();
  int32_t x, y;
  if (tapped(x, y)) handleTap(x, y);
  savePage();
  const uint32_t silence = millis() - lastData;
  if (screen == Screen::Dashboard && silence > LOST_MS) showWaiting();
  if (screen == Screen::Waiting && silence > SLEEP_MS) {
    // The PC is off or suspended, but the USB port still supplies power.
    lcd.setBrightness(0);
    screen = Screen::Asleep;
  }
  if (screen == Screen::Dashboard && showsProcesses() && millis() - lastRequest >= PROCESSES_MS)
    requestProcesses();
  static uint32_t lastFrame = 0;
  // Drawing takes too long while a picture is received.
  const bool receiving = status.cover.rows > 0 && !status.cover.complete() && millis() - lastCover < 200;
  if (screen == Screen::Dashboard && !receiving && millis() - lastFrame >= SCROLL_FRAME_MS) {
    lastFrame = millis();
    dashboardAnimate(status, page);
  }
  if (screen == Screen::Waiting && millis() - lastFrame >= FRAME_MS) {
    lastFrame = millis();
    dashboardAnimateWaiting(lastFrame - waitingSince);
  }
  delay(2);
}
