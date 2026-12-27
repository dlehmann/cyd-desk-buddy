// Calendar calculations. Months are 1 to 12, weekdays 0 (Monday) to 6 (Sunday).
#pragma once

inline bool isLeapYear(int year) { return (year % 4 == 0 && year % 100 != 0) || year % 400 == 0; }

inline int daysInMonth(int year, int month) {
  if (month == 2) return isLeapYear(year) ? 29 : 28;
  return month == 4 || month == 6 || month == 9 || month == 11 ? 30 : 31;
}

inline int dayOfYear(int year, int month, int day) {
  for (int m = 1; m < month; m++) day += daysInMonth(year, m);
  return day;
}

inline int weekday(int year, int month, int day) {
  const int y = year - 1;
  return (y * 365 + y / 4 - y / 100 + y / 400 + dayOfYear(year, month, day) - 1) % 7;
}

// ISO 8601 week number.
inline int weekNumber(int year, int month, int day) {
  const int week = (dayOfYear(year, month, day) - weekday(year, month, day) + 9) / 7;
  if (week == 0) return weekNumber(year - 1, 12, 31);
  // The last days of December belong to week 1 if their Thursday is in the next year.
  if (week == 53 && 31 - day + weekday(year, month, day) < 3) return 1;
  return week;
}
