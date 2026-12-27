// Draws the pages: usage of the hardware, programs, network, media, a stopwatch, and a calendar.
#pragma once
#include "display.h"
#include "status.h"

enum class Page { Hardware, Processes, GpuProcesses, Network, Media, Stopwatch, Calendar };
constexpr int PAGE_COUNT = 7;

void dashboardBegin(CydDisplay& display);
void dashboardDraw(const Status& status, Page page);
// Moves long titles on the media page and the time of the stopwatch; call it repeatedly.
void dashboardAnimate(const Status& status, Page page);
// True if a tap at this height starts or stops the stopwatch on its page.
bool dashboardIsStopwatchAt(int y);
// Shows the waiting screen; its bars move when dashboardAnimateWaiting() is called repeatedly.
void dashboardWaiting();
void dashboardAnimateWaiting(uint32_t ms);
