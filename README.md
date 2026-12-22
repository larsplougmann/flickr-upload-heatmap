# Flickr upload heatmap

See which months are missing from your Flickr photos. This script asks Flickr how many photos you have for each month, then builds a page with a month-by-month heatmap and a list of your thin stretches, longest first.

![Heatmap of photos per month, with thin and empty months outlined in orange](sample.png)

*The screenshot uses made-up numbers.*

On the page you can:

- switch between **date taken** (months missing from your record) and **upload date** (months when you stopped posting)
- change what counts as a thin month; it starts at fewer than 10 photos
- choose which year to start from

## What you need

- Python 3.9 or newer. There is nothing else to install.
- Your own Flickr API key and secret. [Flickr offers API keys only to Pro subscribers](https://www.flickrhelp.com/hc/en-us/articles/4404070036884-Flickr-API).

To see how it looks first, run the demo. It needs no key:

```
python3 flickr_heatmap.py --demo
```

## Use it

1. [Request a non-commercial API key](https://www.flickr.com/services/api/misc.api_keys.html) from Flickr.
2. Download `flickr_heatmap.py`.
3. Run it in a terminal, from the folder you saved it in:

   ```
   python3 flickr_heatmap.py
   ```

4. Enter your key and secret, then approve read-only access when Flickr opens in your browser.

The heatmap opens when it's ready and is saved as `flickr-heatmap.html` next to the script. Run the script again whenever you want fresh numbers. You won't need to sign in again.

## Options

| Option | What it does |
|---|---|
| `--demo` | Builds a sample page with made-up numbers |
| `--threshold 20` | Counts months with fewer than 20 photos as thin |
| `--out page.html` | Saves the page somewhere else |
| `--no-open` | Doesn't open the page when it's done |
| `--paste` | Signs in by pasting an address, for a computer without a browser |
| `--forget` | Deletes the saved key and sign-in from your computer |

You can also supply the key and secret as `FLICKR_API_KEY` and `FLICKR_API_SECRET` environment variables.

## Your privacy

- The script asks Flickr for **read-only** access. It can't change or delete anything.
- It contacts only Flickr. Your counts go into a page on your own computer.
- Your key, secret and sign-in are saved unencrypted in `~/.config/flickr-heatmap/credentials.json`. On macOS and Linux, only your user account can read that file. Never share it.
- To withdraw access, run `--forget` and also remove the app in your Flickr account settings.

## Good to know

- Photos without a camera date use their upload time as the date taken, so scans can land in the wrong month.
- Upload months follow your computer's time zone.
- The current month isn't counted as thin, because it isn't over.
- If the monthly counts don't add up to Flickr's own total, the script tells you.

## Notice

This product uses the Flickr API but is not endorsed or certified by SmugMug, Inc.

## License

[MIT](LICENSE)
