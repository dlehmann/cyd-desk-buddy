# CYD Desk Buddy

Shows the CPU, GPU, RAM and disk usage of a Linux PC on a "Cheap Yellow Display"
(ESP32-2432S028R, 320x240), with temperatures and load curves of the last minute. A second page lists
the programs that use the most CPU and RAM, a third one does the same for the GPU and its memory. The
others show download, upload and the local IP address, the playing media with its remaining time, a stopwatch,
a timer, and the time with a calendar and the uptime. Tap the display to switch pages; on the stopwatch tap the lower
half. The page of the timer uses all taps itself, so leave it with the keyboard shortcuts. The display remembers the
shown page across restarts.

![First page with example values](docs/screenshot.png)
![Process page with example values](docs/screenshot-processes.png)
![GPU process page with example values](docs/screenshot-gpu-processes.png)
![Network page with example values](docs/screenshot-network.png)
![Media page with example values](docs/screenshot-media.png)
![Stopwatch with example values](docs/screenshot-stopwatch.png)
![Timer with example values](docs/screenshot-timer.png)
![Calendar with example values](docs/screenshot-calendar.png)

The display is connected by USB. A small Python program on the PC measures the values once per second
and sends them over the serial port. No Wi-Fi, no Python packages.

## Requirements

- ESP32-2432S028R ("CYD", 2.8 inch). Its three known panel types are detected automatically; boards of
  other sizes use different pins and are not supported.
- Linux with systemd and Python 3.10 or newer
- Optional: `ffmpeg` for the pictures of the playing media, an NVIDIA card with the proprietary driver for the GPU
  values
- [PlatformIO](https://platformio.org/install/cli) to flash the display

## Install

Flash the display:

```bash
pio run -t upload
```

Try the PC program:

```bash
host/cyd_pc_status.py --disk System=/ --disk Data=/mnt/data
```

| Option | Meaning |
| --- | --- |
| `--disk NAME=/path` | File system to show, at most two. Default: `System=/` |
| `--brightness PERCENT` | Backlight, default 100 |
| `--port PATH` | Serial port, if the display is not found automatically |
| `--exit-on-unplug` | Exit instead of waiting when no display is connected |
| `--kde-stopwatch-key` | Use Ctrl + Volume Mute in KDE Plasma for the stopwatch and the timer |
| `--print` | Print the values instead of sending them |

Your user needs access to the serial port (group `uucp` on Arch, `dialout` on Debian).

### Keyboard shortcuts

The program switches to the next page on `SIGUSR1` and to the previous one on `SIGUSR2`. `SIGRTMIN+1` starts
and stops the stopwatch, or the timer while its page is shown. On KDE Plasma 6, this sets up Ctrl + Volume Up and Ctrl + Volume Down
for the service described below:

```bash
host/install_kde_shortcuts.sh
```

Ctrl + Volume Mute for the stopwatch and the timer needs no setup: the option `--kde-stopwatch-key` registers it. A short press starts or stops, holding it for 0.8 seconds resets
the timer, or the stopwatch and deletes its runs. The keyboard has to report how
long the key is held; some send only a short pulse.

They can be changed or removed in the system settings under "Shortcuts". In other desktops, bind these commands:

```bash
systemctl --user kill --kill-whom=main --signal=SIGUSR1 cyd-pc-status.service
```

```bash
systemctl --user kill --kill-whom=main --signal=SIGUSR2 cyd-pc-status.service
```

```bash
systemctl --user kill --kill-whom=main --signal=SIGRTMIN+1 cyd-pc-status.service
```

### Start automatically

A systemd user service starts the program whenever the display is plugged in, or is already connected when you
log in. It ends when the display is unplugged. This installs or updates it:

```bash
host/install_service.sh
```

The program is copied to `~/.local/bin/cyd-pc-status`, so this folder is not needed afterwards. Set your options in
`~/.config/cyd-pc-status.conf`, which updates do not change:

```bash
CYD_OPTIONS=--kde-stopwatch-key --disk System=/ --disk Data=/mnt/data
```

Then restart the service:

```bash
systemctl --user restart cyd-pc-status
```

The program keeps the port open. Stop the service before flashing:

```bash
systemctl --user stop cyd-pc-status
pio run -t upload
systemctl --user start cyd-pc-status
```

## Case

![Case on a monitor](case/images/front.png)

`case/` contains a 3D-printable case that sits on top of a monitor like a webcam. It can be tilted, and the
adjustable leg holds it at the back. The mount is made for an HP 27er (7 to 8 mm thick, 10 mm from the top
edge to the picture) and also fits other monitors with a flat back that are up to about 18 mm thick.

You need the four parts in `case/stl/`, 4 screws M3x8, 2 screws M3x16 and 2 M3 nuts. The files are already
oriented for printing without support. The long holes and small ledges are bridged by the printer.

1. Remove the protective film from the display.
2. Place the board in the front half, USB-C on the right. Put the rear half on and fasten it with the M3x8
   screws. They cut their own thread, so stop as soon as they hold.
3. Press the nuts into the mount, then attach the case and the leg with the M3x16 screws. Tighten them until
   the hinges move stiffly.
4. Hook the lip over the front edge of the monitor and press the leg against the back. Felt or thin foam on
   lip and foot protects the monitor. Snap the cable into the channel of the leg.

### Speaker

![Place for the speaker](case/images/speaker.png)

The rear half has room for a round speaker for the alarm of the timer: 8 ohm, 20 mm wide and up to 4.5 mm thick, with a
2-pin 1.25 mm plug for the connector `SPEAK`. A ring marks its place behind the small sound holes.

1. Put thin double-sided tape on the rim of the speaker only, so that the membrane can move.
2. Insulate its back with tape. There are 1.9 mm to the board, and the metal must not touch it.
3. Glue it into the ring with the membrane towards the holes. The gaps in the ring are for the cable and the tab.
4. Unplug USB before you connect the speaker. Neither wire may touch ground.

The display may stand up to 4 mm above the board, with 0.5 mm to spare. Change `DISPLAY_H` if yours is higher. All
dimensions are at the top of `case/build_case.py`:

```bash
blender --background --factory-startup --python case/build_case.py   # STL files
blender --background --factory-startup --python case/check_case.py   # Fit and hinges
blender --background --factory-startup --python case/render_case.py  # Pictures and .blend with illustration
```

## Display

- The dot next to a temperature is green, yellow or red. Limits: CPU 75/90, GPU 75/85, disk 60/70 °C.
- CPU and GPU numbers turn yellow after 10 seconds at 90 % or more, RAM and disk rings at 90 %.
- Without data the display shows moving bars and "Waiting for PC" after 5 seconds and goes dark after a minute.
- The process page adds up all processes of a program. 100 % CPU means all threads of the CPU, unlike in `top`.
  Shared memory is split among its users; for processes of other users, such as root, it is counted in full.
  The bars are relative to the highest value. CPU is measured every 2 seconds, RAM every 10 seconds, and only
  while the page is shown.
- The GPU process page shows the average of the last 10 seconds. The values do not add up to the total, and the driver
  does not assign all of the memory to programs. Video decoding and encoding are not included.
- The network page shows the interface with the default route, which can be a VPN. Its curves are scaled
  to the peak of the last minute. It asks no external service, so the public IP is not shown.
- The media page shows any player or browser that supports MPRIS, preferably one that is playing. Players
  without a title are shown with the file name. Streams without a known length show the time played so far.
  The picture is the cover from the player or the file, or a frame of the video. It needs `ffmpeg` and is taken
  from local files. Only covers of Spotify are downloaded, from `i.scdn.co`; other web addresses are ignored.
  Nothing is sent anywhere else. Requires `busctl` (systemd).
- The stopwatch starts and stops with the shortcut or a tap on the time. Starting it opens its page. Holding the
  shortcut resets it to zero and deletes all stored runs. It keeps
  running while other pages are shown or the display is unplugged. The last 4 runs and their average are
  shown and stored in `~/.local/state/cyd-pc-status/stopwatch.json`.
- The timer has fixed durations of 1, 2, 3, 5, 10, 15, 30 and 60 minutes. While its page is shown, the shortcut or a
  tap on the time starts it with the last duration. Pressing again within 2.5 seconds selects the next duration,
  later it resets the timer. Holding the shortcut always resets it. A tap on a duration starts it directly.
- When the time is up, the display opens the page of the timer, beeps and blinks for 5 seconds, and then shows how long
  ago that was until it is confirmed with the shortcut or a tap. The sound needs a small speaker at the speaker
  connector of the board. The timer is stored in `~/.local/state/cyd-pc-status/countdown.json`.
- The calendar starts the week on Monday and shows ISO week numbers. The uptime includes the time in suspend.
- `--` means that the PC does not provide the value.

RAM temperature is not shown.

## Troubleshooting

See what the service is doing:

```bash
journalctl --user -u cyd-pc-status -n 20
```

- **"Waiting for PC" does not go away:** check that the service is running and that
  `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0` exists. If your board has another name there, use
  `--port` and change the name in `host/cyd-pc-status.service`, including the escaped one in `WantedBy`
  (`systemd-escape -p --suffix=device <path>`). Then install the service again.
- **"no answer from a CYD status display":** the device has the same USB chip but runs other firmware.
  It is left alone until it is plugged in again.
- **Flashing fails because the port is busy:** stop the service first, see above.
- **Colours look like a negative:** change the last argument of the matching `attach()` call in
  `src/display.cpp`.

To remove the service:

```bash
systemctl --user disable --now cyd-pc-status
rm ~/.config/systemd/user/cyd-pc-status.service ~/.config/cyd-pc-status.conf ~/.local/bin/cyd-pc-status
```

## Protocol

921600 baud, one line of JSON per second. Unknown values are `null`:

```json
{"cpu":[21,35],"gpu":[31,52],"ram":[9.2,31.1],"disks":[["System",80,42],["Data",37,35]],"net":[12944481,84562,11368846938,2155605318,"wlan0","192.168.178.30"],"brightness":100}
```

CPU, GPU: percent, °C. RAM: used, total in GiB. Disks: name, percent, °C.
Net: download and upload in bytes per second, bytes received and sent since boot, interface, IPv4 address;
`null` without a connection.

The media follow in a line of their own, `null` if no player is running:

```json
{"media":["Player","Title","Artist",94,232,true]}
```

Position and length in seconds (length 0 if unknown), playing.

The picture is sent once per title, as 96 lines with the row and its 96 pixels (RGB565, high byte first, Base64).
`cover` alone removes it:

```
cover 0 KN0o3SjdKN0o3Q...
```

The process page requests its values with the line `processes`. The answer lists the programs with the highest
CPU usage (percent of the whole CPU) and memory (GiB), at most 4 each:

```json
{"processes":[[["blender",12.4],["firefox",5.1]],[["firefox",2.31],["blender",1.84]]]}
```

The GPU process page sends the line `gpu processes`. Its answer has the same two lists for the GPU, followed by the
used and total memory in GiB (`null` if unknown):

```json
{"gpu_processes":[[["blender",61.5],["kwin_wayland",6.2]],[["blender",3.418],["plasmashell",0.207]],[4.6,8.0]]}
```

The clock is sent when it changes: time, year, month, day, minutes since boot, and time or date of the boot:

```json
{"clock":["20:52",2026,12,27,252,"16:40"]}
```

The stopwatch is sent when it changes: running, time, average, and the last runs with the time of day at which
they ended. Durations are in milliseconds:

```json
{"timer":[false,6020,1265500,[[6020,"21:28"],[754300,"21:12"]]]}
```

The timer is sent when it changes: running, time left, time left to select another duration, index of the selected
duration, time of day at which it ends, and the durations in minutes. The other times are in milliseconds. The time
left is negative after the alarm. The display counts down and sounds the alarm on its own:

```json
{"countdown":[true,180000,2500,2,"21:31",[1,2,3,5,10,15,30,60]]}
```

The lines `next` and `prev` switch the page, `show stopwatch` and `show countdown` open the stopwatch and the timer.
The display sends `timer toggle` or `countdown toggle` when the time on these pages is tapped, and
`countdown start INDEX` for a tap on a duration. It reports the shown page, for example `page countdown`, when it
changes and as the answer to `page?`.

The display answers `?` with `cyd-pc-status 1`. The PC program sends data only after this answer, because
many other boards use the same USB chip.

## Development

- `src/display.cpp`: detects which of the three panel types of this board is fitted.
- `src/dashboard.cpp`: draws the pages.
- `src/calendar.h`: weekdays and week numbers.
- `src/status.cpp`: parses the received values.
- `src/fonts.h`: generated by `tools/generate_fonts.py` from Noto Sans (SIL Open Font License).
- The `cyd-debug` environment adds the serial command `s`, which sends a screenshot (RGB565),
  and `t X Y`, which acts like a tap.

## License

[MIT](LICENSE). The font data in `src/fonts.h` comes from Noto Sans and is under the
[SIL Open Font License 1.1](https://openfontlicense.org).
