// Draws the pages: usage of the hardware, programs, network, media, a stopwatch, a timer, and a calendar.
#pragma once
#include "display.h"
#include "status.h"

enum class Page { Hardware, Processes, GpuProcesses, Network, Media, Stopwatch, Countdown, Calendar };
constexpr int PAGE_COUNT = 8;

void dashboardBegin(CydDisplay& display);
void dashboardDraw(const Status& status, Page page);
// Moves long titles on the media page and the time of the stopwatch and the timer; call it repeatedly.
void dashboardAnimate(const Status& status, Page page);
// True if a tap at this height starts or stops the stopwatch on its page.
bool dashboardIsStopwatchAt(int y);
// What a tap on the page of the timer hits: the index of a duration, or one of these.
constexpr int TAP_TIME = -1, TAP_NOTHING = -2;
int dashboardCountdownAt(const Countdown& countdown, int x, int y);
// Shows the waiting screen; its bars move when dashboardAnimateWaiting() is called repeatedly.
void dashboardWaiting();
void dashboardAnimateWaiting(uint32_t ms);
