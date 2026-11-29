# Power Hog Finder

Find out which device in your home costs the most electricity. Power Hog Finder takes the energy or power sensors of your smart plugs and calculates for each device what it costs **per day, per month and per year**. A bundled card ranks your biggest power hogs.

- Works with any smart plug that reports energy (kWh) or power (W): Zigbee, Shelly, Tasmota, TP-Link, FRITZ!DECT and others
- Fixed price in ct/kWh, or a price sensor for dynamic tariffs such as Tibber: every hour is priced with the price of that hour
- Uses the statistics Home Assistant already records, so new devices show values from the past days right away
- Card included, registered automatically, no extra resource needed
- English and German

## Installation

### HACS
1. In HACS, open the menu → **Custom repositories**, add `https://github.com/Cangos655/power-hog-finder` as type **Integration**.
2. Install **Power Hog Finder** and restart Home Assistant.

### Manual
Copy `custom_components/power_hog_finder` into your `config/custom_components` folder and restart Home Assistant.

Requires Home Assistant 2025.3 or newer.

## Setup

1. **Settings → Devices & services → Add integration → Power Hog Finder.**
2. Enter your electricity price in ct/kWh. With a dynamic tariff, also pick your price sensor.
3. Open the integration and click **Add device** for every smart plug. Pick its energy sensor (kWh). If the plug only reports power (W), pick that instead.

Under **Configure** you can change the price and average over the last 7 or 30 days.

## Sensors

For each device:

| Sensor | Meaning |
|---|---|
| Cost per day / month / year | Average cost, projected from the chosen period |
| Energy per day | Average consumption in kWh per day |

Overview:

| Sensor | Meaning |
|---|---|
| Total cost per month | All devices together; also holds the ranking for the card |
| Biggest power hog | Name of the device that costs the most |

Values are recalculated once an hour. A device without data yet shows *unknown*, not 0.

## The card

Add the card **Power Hog Finder** to a dashboard, or in YAML:

```yaml
type: custom:power-hog-finder-card
period: month   # day | month | year
rows: 5         # rows before "Show more"
```

Tap a device to open its cost sensor.

## How it calculates

For every full hour of the chosen period, Power Hog Finder takes the device's consumption from the long-term statistics (energy sensors: the change of the meter; power sensors: the hourly average in W) and multiplies it with the price of that hour. The sum is divided by the number of hours with data and scaled to a day. A month is 30.44 days, a year 365 days.

## Support

Power Hog Finder is free and stays free. If it is useful to you and you would like to support the project, I'd appreciate a coffee: [paypal.me/itrend24](https://www.paypal.me/itrend24)
