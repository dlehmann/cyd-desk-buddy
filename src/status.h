// Values received from the PC.
#pragma once
#include <Arduino.h>

constexpr int HISTORY = 60;     // Seconds shown in the load curves.
constexpr int MAX_DISKS = 2;
constexpr int NO_VALUE = -1;    // The PC cannot measure this.

struct Load {
  int percent = NO_VALUE;
  int temperature = NO_VALUE;
  uint8_t history[HISTORY] = {};  // Oldest first.

  void add(int newPercent, int newTemperature);
  // True if the load stayed high for a while, not just for a short peak.
  bool busy() const;
};

struct Disk {
  String name;
  int percent = NO_VALUE;
  int temperature = NO_VALUE;
};

struct Network {
  bool online = false;
  uint32_t down = 0, up = 0;                 // Bytes per second
  uint32_t downHistory[HISTORY] = {}, upHistory[HISTORY] = {};
  uint64_t received = 0, sent = 0;           // Bytes since the PC was started
  String interface, address;

  void add(uint32_t newDown, uint32_t newUp);
};

struct Media {
  bool available = false;           // False if no player is running.
  bool playing = false;
  String player, title, artist;
  int position = 0, length = 0;     // Seconds; the length is 0 if it is unknown.
};

struct Cover {
  static constexpr int SIZE = 96;
  uint16_t pixels[SIZE * SIZE];     // RGB565 in the byte order of the display
  int rows = 0;                     // Received so far

  bool complete() const { return rows == SIZE; }
  // Handles a line "cover" (no picture) or "cover ROW BASE64". True if the page has to be drawn again.
  bool receive(const char* line);
};

constexpr int MAX_PROGRAMS = 4;

struct Programs {
  struct Program {
    String name;
    float value;                    // Percent of the whole CPU, or GiB
  };
  Program list[MAX_PROGRAMS];       // Highest first
  int count = 0;
};

constexpr int MAX_RUNS = 4;

struct Timer {
  struct Run {
    uint32_t ms;
    String end;                     // Time of day
  };
  bool running = false;
  uint32_t base = 0, received = 0;  // Milliseconds measured at the time of receipt
  uint32_t average = 0;
  Run runs[MAX_RUNS];               // Newest first
  int runCount = 0;

  uint32_t elapsed() const { return running ? base + (millis() - received) : base; }
};

constexpr int MAX_DURATIONS = 8;
constexpr int32_t ALARM_MS = 5000;  // Sound and blinking

struct Countdown {
  bool running = false;             // Also after the alarm, until it is confirmed
  int32_t base = 0;                 // Milliseconds left at the time of receipt, negative after the alarm
  uint32_t received = 0;
  uint32_t choosingFor = 0;         // Milliseconds in which another press selects the next duration
  int selected = 0;
  String end;                       // Time of day
  int minutes[MAX_DURATIONS] = {};
  int durationCount = 0;

  int32_t left() const { return running ? base - (int32_t)(millis() - received) : base; }
  int32_t total() const { return minutes[selected] * 60000; }
  bool expired() const { return running && left() <= 0; }
  bool choosing() const { return running && millis() - received < choosingFor; }
};

struct Clock {
  String time;                      // HH:MM, empty if not received yet
  int year = 2000, month = 1, day = 1;
  int uptime = 0;                   // Minutes
  String since;                     // Time or date of the boot
};

enum class Update { None, Values, Media, Timer, Countdown, Clock, Programs, GpuPrograms };

struct Status {
  Load cpu, gpu;
  float ramUsed = 0, ramTotal = 0;  // GiB
  Disk disks[MAX_DISKS];
  int diskCount = 0;
  Network network;
  Media media;
  Cover cover;
  Programs cpuPrograms, ramPrograms, gpuPrograms, vramPrograms;
  float vramUsed = 0, vramTotal = 0;  // GiB, total is 0 if unknown
  Timer timer;
  Countdown countdown;
  Clock clock;
  int brightness = 100;             // Percent

  // Parses one line of JSON, see README.md, and tells what it contained.
  Update parse(const char* line);
};
