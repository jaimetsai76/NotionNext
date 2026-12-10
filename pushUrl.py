import argparse
import random
import sys
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

import requests


# Daily URL submission cap. Keep this at or below each provider's current quota.
QUOTA = 100
REQUEST_TIMEOUT = 30
USER_AGENT = "JaimeTsai-URL-Submitter/1.0"


def parse_sitemap(site):
    """Fetch and parse the site's sitemap, returning every URL in its <loc> elements."""
    sitemap_url = f"{site.rstrip('/')}/sitemap.xml"
    response = requests.get(
        sitemap_url,
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise RuntimeError(f"Sitemap XML could not be parsed: {exc}") from exc

    # The wildcard namespace form works with the standard sitemap XML namespace.
    urls = [
        node.text.strip()
        for node in root.findall(".//{*}loc")
        if node.text and node.text.strip()
    ]
    if not urls:
        raise RuntimeError(f"No <loc> URLs were found in {sitemap_url}")

    return urls


def push_to_bing(site, urls, api_key):
    endpoint = (
        "https://ssl.bing.com/webmaster/api.svc/json/"
        f"SubmitUrlbatch?apikey={api_key}"
    )
    payload = {"siteUrl": site, "urlList": urls}

    response = requests.post(
        endpoint,
        json=payload,
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": USER_AGENT},
    )
    response.raise_for_status()

    # The documented Bing JSON endpoint may return {"d": null}.
    # A non-2xx response is treated as a real workflow failure.
    try:
        result = response.json()
    except ValueError:
        result = None

    if isinstance(result, dict) and "ErrorCode" in result:
        raise RuntimeError(
            f"Bing rejected the submission: "
            f"{result.get('Message', result.get('ErrorCode'))}"
        )

    print(f"Bing accepted the batch request (HTTP {response.status_code}).")
    if result is not None:
        print(f"Bing response: {result}")


def push_to_baidu(site, urls, token):
    # Keep the endpoint compatible with Baidu's documented link-submission API.
    site_host = urlsplit(site).netloc
    if not site_host:
        raise ValueError(f"Could not extract hostname from site URL: {site}")
    api_url = f"http://data.zz.baidu.com/urls?site={site_host}&token={token}"
    payload = "\n".join(urls)
    headers = {
        "Content-Type": "text/plain",
        "User-Agent": USER_AGENT,
    }

    response = requests.post(
        api_url,
        data=payload,
        headers=headers,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError("Baidu returned a non-JSON response.") from exc

    if not isinstance(result, dict):
        raise RuntimeError(f"Unexpected Baidu response: {result!r}")

    if "error" in result:
        raise RuntimeError(
            f"Baidu rejected the submission: "
            f"{result.get('message', result.get('error'))}"
        )

    if "success" not in result:
        raise RuntimeError(f"Unexpected Baidu response: {result}")

    print(
        "Baidu responded successfully: "
        f"accepted={result.get('success')}, "
        f"remaining_quota={result.get('remain', 'not reported')}."
    )


def main():
    parser = argparse.ArgumentParser(description="Submit sitemap URLs to search engines.")
    parser.add_argument("--url", required=True, help="Website root URL, e.g. https://jaimetsai.com")
    parser.add_argument("--bing_api_key", default="", help="Bing Webmaster API key")
    parser.add_argument("--baidu_token", default="", help="Baidu link-submission token")
    args = parser.parse_args()

    site = args.url.strip().rstrip("/")
    if not site.startswith(("https://", "http://")):
        parser.error("--url must begin with https:// or http://")

    # Validate and read the sitemap even when credentials are not set.
    urls = parse_sitemap(site)
    print(f"Sitemap OK: found {len(urls)} URLs at {site}/sitemap.xml")

    if len(urls) > QUOTA:
        urls = random.sample(urls, QUOTA)
        print(f"Daily cap applied: selected {len(urls)} URLs.")

    providers = []
    if args.baidu_token:
        providers.append("Baidu")
    if args.bing_api_key:
        providers.append("Bing")

    if not providers:
        message = (
            "Sitemap is reachable, but neither BAIDU_TOKEN nor BING_API_KEY "
            "is configured. No URLs were submitted."
        )
        print(f"::warning::{message}")
        print(message)
        return 0

    failures = []

    if args.baidu_token:
        try:
            print("Submitting URLs to Baidu...")
            push_to_baidu(site, urls, args.baidu_token)
        except Exception as exc:
            failures.append(f"Baidu: {str(exc).replace(args.baidu_token, '[redacted]')}")

    if args.bing_api_key:
        try:
            print("Submitting URLs to Bing...")
            push_to_bing(site, urls, args.bing_api_key)
        except Exception as exc:
            failures.append(f"Bing: {str(exc).replace(args.bing_api_key, '[redacted]')}")

    if failures:
        for failure in failures:
            print(f"::error::{failure}")
        return 1

    print(f"Submission requests completed for: {', '.join(providers)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
