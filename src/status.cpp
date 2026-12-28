#include "status.h"

#include <ArduinoJson.h>
#include <mbedtls/base64.h>

void Load::add(int newPercent, int newTemperature) {
  percent = newPercent < 0 ? NO_VALUE : min(newPercent, 100);
  temperature = newTemperature;
  memmove(history, history + 1, HISTORY - 1);
  history[HISTORY - 1] = max(percent, 0);
}

bool Load::busy() const {
  constexpr int SECONDS = 10, LIMIT = 90;
  int sum = 0;
  for (int i = HISTORY - SECONDS; i < HISTORY; i++) sum += history[i];
  return sum >= SECONDS * LIMIT;
}

void Network::add(uint32_t newDown, uint32_t newUp) {
  down = newDown;
  up = newUp;
  memmove(downHistory, downHistory + 1, sizeof(downHistory) - sizeof(downHistory[0]));
  memmove(upHistory, upHistory + 1, sizeof(upHistory) - sizeof(upHistory[0]));
  downHistory[HISTORY - 1] = down;
  upHistory[HISTORY - 1] = up;
}

bool Cover::receive(const char* line) {
  const char* data = strchr(line, ' ');
  if (!data) {
    const bool shown = complete();
    rows = 0;
    return shown;
  }
  char* end;
  const int row = strtol(data, &end, 10);
  if (row == 0) rows = 0;
  if (row != rows || row >= SIZE || *end != ' ') return false;  // A line got lost.
  size_t length = 0;
  if (mbedtls_base64_decode((uint8_t*)&pixels[row * SIZE], SIZE * 2, &length, (const uint8_t*)end + 1,
                            strlen(end + 1)) || length != SIZE * 2)
    return false;
  rows++;
  return complete();
}

static void parsePrograms(JsonArray rows, Programs& programs) {
  programs.count = 0;
  for (JsonArray row : rows) {
    if (programs.count == MAX_PROGRAMS) break;
    programs.list[programs.count++] = {row[0] | "", row[1] | 0.0f};
  }
}

Update Status::parse(const char* line) {
  JsonDocument doc;
  if (deserializeJson(doc, line)) return Update::None;
  if (!doc["media"].isUnbound()) {
    JsonArray m = doc["media"];
    media = {};
    if (m.isNull()) return Update::Media;
    media.available = true;
    media.player = m[0] | "";
    media.title = m[1] | "";
    media.artist = m[2] | "";
    media.position = m[3] | 0;
    media.length = m[4] | 0;
    media.playing = m[5] | false;
    return Update::Media;
  }
  if (JsonArray t = doc["timer"]; !t.isNull()) {
    timer.running = t[0] | false;
    timer.base = t[1] | 0u;
    timer.received = millis();
    timer.average = t[2] | 0u;
    timer.runCount = 0;
    for (JsonArray run : t[3].as<JsonArray>()) {
      if (timer.runCount == MAX_RUNS) break;
      timer.runs[timer.runCount++] = {run[0] | 0u, run[1] | ""};
    }
    return Update::Timer;
  }
  if (JsonArray c = doc["countdown"]; !c.isNull()) {
    countdown.running = c[0] | false;
    countdown.base = c[1] | 0;
    countdown.received = millis();
    countdown.choosingFor = c[2] | 0u;
    countdown.end = c[4] | "";
    countdown.durationCount = 0;
    for (JsonVariant minutes : c[5].as<JsonArray>()) {
      if (countdown.durationCount == MAX_DURATIONS) break;
      countdown.minutes[countdown.durationCount++] = minutes | 1;
    }
    countdown.selected = constrain(c[3] | 0, 0, max(0, countdown.durationCount - 1));
    return Update::Countdown;
  }
  if (JsonArray p = doc["processes"]; !p.isNull()) {
    parsePrograms(p[0], cpuPrograms);
    parsePrograms(p[1], ramPrograms);
    return Update::Programs;
  }
  if (JsonArray p = doc["gpu_processes"]; !p.isNull()) {
    parsePrograms(p[0], gpuPrograms);
    parsePrograms(p[1], vramPrograms);
    vramUsed = p[2][0] | 0.0f;
    vramTotal = p[2][1] | 0.0f;
    return Update::GpuPrograms;
  }
  if (JsonArray c = doc["clock"]; !c.isNull()) {
    clock.time = c[0] | "";
    clock.year = constrain(c[1] | 2000, 1970, 9999);
    clock.month = constrain(c[2] | 1, 1, 12);
    clock.day = c[3] | 1;
    clock.uptime = c[4] | 0;
    clock.since = c[5] | "";
    return Update::Clock;
  }
  if (!doc["cpu"].is<JsonArray>()) return Update::None;
  cpu.add(doc["cpu"][0] | NO_VALUE, doc["cpu"][1] | NO_VALUE);
  gpu.add(doc["gpu"][0] | NO_VALUE, doc["gpu"][1] | NO_VALUE);
  ramUsed = doc["ram"][0] | 0.0f;
  ramTotal = doc["ram"][1] | 0.0f;
  brightness = constrain(doc["brightness"] | 100, 5, 100);
  JsonArray net = doc["net"];
  network.online = !net.isNull();
  network.add(net[0] | 0u, net[1] | 0u);
  network.received = net[2] | (uint64_t)0;
  network.sent = net[3] | (uint64_t)0;
  network.interface = net[4] | "";
  network.address = net[5] | "";
  diskCount = 0;
  for (JsonArray d : doc["disks"].as<JsonArray>()) {
    if (diskCount == MAX_DISKS) break;
    disks[diskCount++] = {d[0] | "", d[1] | NO_VALUE, d[2] | NO_VALUE};
  }
  return Update::Values;
}
