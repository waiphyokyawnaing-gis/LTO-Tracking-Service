import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Optional, TypedDict
from urllib.parse import quote, urlsplit, urlunsplit
from PIL import Image, ExifTags

import exifread
import httpx

logger = logging.getLogger(__name__)


class PhotoMetadata(TypedDict):
    latitude: Optional[float]
    longitude: Optional[float]
    direction: Optional[float]
    accuracy: Optional[float]
    timestamp: Optional[datetime]


def _empty_metadata() -> PhotoMetadata:
    return {
        "latitude": None,
        "longitude": None,
        "direction": None,
        "accuracy": None,
        "timestamp": None,
    }


def _sanitize_url(url: str) -> str:
    """Safely percent-encode spaces/special characters in the URL path."""
    parts = urlsplit(url.strip())
    encoded_path = quote(parts.path, safe="/%")
    return urlunsplit((parts.scheme, parts.netloc, encoded_path, parts.query, parts.fragment))


def rational_to_float(value) -> Optional[float]:
    """Convert EXIF rational values into float."""
    try:
        if hasattr(value, "num") and hasattr(value, "den"):
            if value.den == 0:
                return None
            return float(value.num) / float(value.den)
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return None


def convert_to_degrees(value) -> Optional[float]:
    """Convert GPS Degrees, Minutes, Seconds to decimal degrees."""
    try:
        values = value.values
        if len(values) != 3:
            return None

        d, m, s = (rational_to_float(x) for x in values)
        if None in (d, m, s):
            return None

        return d + (m / 60.0) + (s / 3600.0)
    except (AttributeError, TypeError, ValueError):
        return None


def parse_exif_datetime(tags: dict) -> Optional[datetime]:
    """Extract photo capture timestamp (with timezone offset if present)."""
    date_tags = (
        "EXIF DateTimeOriginal",
        "EXIF DateTimeDigitized",
        "Image DateTime",
    )

    for tag_name in date_tags:
        tag = tags.get(tag_name)
        if not tag:
            continue

        try:
            timestamp = datetime.strptime(str(tag).strip(), "%Y:%m:%d %H:%M:%S")

            offset_tag = tags.get("EXIF OffsetTimeOriginal")
            if tag_name == "EXIF DateTimeOriginal" and offset_tag:
                offset = str(offset_tag).strip()
                if len(offset) >= 6 and offset[0] in ("+", "-"):
                    sign = 1 if offset[0] == "+" else -1
                    hours, minutes = map(int, offset[1:].split(":"))
                    tz = timezone(sign * timedelta(hours=hours, minutes=minutes))
                    timestamp = timestamp.replace(tzinfo=tz)

            return timestamp
        except (ValueError, TypeError):
            continue

    return None


# def extract_gps_metadata(image_bytes: BytesIO) -> PhotoMetadata:
#     """Extract GPS coordinates, direction, accuracy, and timestamp from image bytes."""
#     image_bytes.seek(0)
#     tags = exifread.process_file(image_bytes, details=True, strict=False)

#     latitude = None
#     longitude = None
#     direction = None
#     accuracy = None

#     # GPS Latitude & Longitude
#     lat_tag = tags.get("GPS GPSLatitude")
#     lon_tag = tags.get("GPS GPSLongitude")
#     lat_ref = tags.get("GPS GPSLatitudeRef")
#     lon_ref = tags.get("GPS GPSLongitudeRef")

#     if lat_tag and lon_tag:
#         latitude = convert_to_degrees(lat_tag)
#         longitude = convert_to_degrees(lon_tag)

#         if latitude is not None and str(lat_ref).strip().upper() != "N":
#             latitude = -latitude
#         if longitude is not None and str(lon_ref).strip().upper() != "E":
#             longitude = -longitude

#     # GPS Image Direction
#     # direction_tag = tags.get("GPS GPSImgDirection")
#     # if direction_tag:
#     #     try:
#     #         direction = rational_to_float(direction_tag.values[0])
#     #         if direction is not None:
#     #             direction %= 360.0
#     #     except (IndexError, AttributeError, TypeError):
#     #         direction = None

#     # GPS Accuracy
#     accuracy_tag = tags.get("GPS GPSHPositioningError") or tags.get("GPS Tag 0x001F")
#     if accuracy_tag:
#         try:
#             accuracy = rational_to_float(accuracy_tag.values[0])
#         except (IndexError, AttributeError, TypeError):
#             accuracy = None

#     timestamp = parse_exif_datetime(tags)

#     return {
#         "latitude": latitude,
#         "longitude": longitude,
#         # "direction": direction,
#         "accuracy": accuracy,
#         "timestamp": timestamp,
#     }


async def extract_exif_data(
    url: str,
    proxy: Optional[str] = None,
) -> PhotoMetadata:
    """
    Download an image asynchronously and extract EXIF metadata in a worker thread.
    Set IMAGE_PROXY_URL in your .env if a local VPN proxy is needed.
    """
    safe_url = _sanitize_url(url)
    proxy_url = proxy or os.getenv("IMAGE_PROXY_URL")

    timeout = httpx.Timeout(connect=60.0, read=60.0, write=15.0, pool=15.0)
    transport = httpx.AsyncHTTPTransport(retries=3)

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            proxy=proxy_url,
            trust_env=True,  # Respects HTTP_PROXY / HTTPS_PROXY env vars
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(safe_url)
            response.raise_for_status()

            content_type = response.headers.get("Content-Type", "").lower()
            if content_type and not (
                "image" in content_type or "octet-stream" in content_type
            ):
                raise ValueError(f"URL did not return an image: {content_type}")

            image_bytes = BytesIO(response.content)

        # Run CPU-bound EXIF parsing off the FastAPI event loop
        metadata = await asyncio.to_thread(extract_gps_metadata, image_bytes)
        logger.info("EXIF extraction result for %s: %s", safe_url, metadata)
        return metadata

    except httpx.HTTPStatusError as e:
        logger.error(
            "Image HTTP status error %s for %s | body: %s",
            e.response.status_code,
            safe_url,
            e.response.text[:200],
        )
    except httpx.HTTPError as e:
        logger.error(
            "Image download error (%s): %r | url: %s",
            type(e).__name__,
            e,
            safe_url,
        )
    except Exception as e:
        logger.exception("EXIF extraction error (%s) for %s", type(e).__name__, safe_url)

    return _empty_metadata()


def convert_to_degrees(value) -> Optional[float]:
    """Convert GPS DMS, DM, or decimal degree values to float."""
    try:
        values = value.values if hasattr(value, "values") else value

        if isinstance(values, (int, float)):
            return float(values)

        if not isinstance(values, (list, tuple)) or len(values) == 0:
            return None

        nums = [rational_to_float(x) for x in values]
        if any(x is None for x in nums):
            return None

        if len(nums) == 3:
            return nums[0] + (nums[1] / 60.0) + (nums[2] / 3600.0)
        if len(nums) == 2:
            return nums[0] + (nums[1] / 60.0)
        if len(nums) == 1:
            return nums[0]

        return None
    except (AttributeError, TypeError, ValueError):
        return None


def _extract_lat_lon_with_pillow(image_bytes: BytesIO) -> tuple[Optional[float], Optional[float]]:
    """Fallback GPS extraction using Pillow if exifread misses lat/lon."""
    try:
        image_bytes.seek(0)
        with Image.open(image_bytes) as img:
            exif = img.getexif()
            if not exif:
                return None, None

            gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
            if not gps_ifd:
                return None, None

            # 1: LatRef, 2: Lat, 3: LonRef, 4: Lon
            lat_val = gps_ifd.get(2)
            lon_val = gps_ifd.get(4)
            lat_ref = gps_ifd.get(1)
            lon_ref = gps_ifd.get(3)

            lat = convert_to_degrees(lat_val) if lat_val is not None else None
            lon = convert_to_degrees(lon_val) if lon_val is not None else None

            if lat is not None and lat_ref and str(lat_ref).strip().upper() == "S":
                lat = -abs(lat)
            if lon is not None and lon_ref and str(lon_ref).strip().upper() == "W":
                lon = -abs(lon)

            return lat, lon
    except Exception as e:
        logger.debug("Pillow GPS fallback failed: %s", e)
        return None, None


def extract_gps_metadata(image_bytes: BytesIO) -> PhotoMetadata:
    """Extract GPS coordinates, direction, accuracy, and timestamp from image bytes."""
    image_bytes.seek(0)
    tags = exifread.process_file(image_bytes, details=True, strict=False)

    latitude = None
    longitude = None
    direction = None
    accuracy = None

    # 1. GPS Latitude & Longitude (Ref မပါလည်း ဖတ်မည်)
    lat_tag = tags.get("GPS GPSLatitude")
    lon_tag = tags.get("GPS GPSLongitude")
    lat_ref = tags.get("GPS GPSLatitudeRef")
    lon_ref = tags.get("GPS GPSLongitudeRef")

    if lat_tag and lon_tag:
        latitude = convert_to_degrees(lat_tag)
        longitude = convert_to_degrees(lon_tag)

        if latitude is not None and lat_ref and str(lat_ref).strip().upper() == "S":
            latitude = -abs(latitude)
        if longitude is not None and lon_ref and str(lon_ref).strip().upper() == "W":
            longitude = -abs(longitude)

    # 2. exifread နဲ့ Lat/Long မရရင် Pillow နဲ့ ထပ်စမ်းမည်
    if latitude is None or longitude is None:
        pil_lat, pil_lon = _extract_lat_lon_with_pillow(image_bytes)
        if latitude is None:
            latitude = pil_lat
        if longitude is None:
            longitude = pil_lon

    # Debug log: ဒါတောင် None ဖြစ်နေသေးရင် ဘာ GPS tag တွေပါလဲ ကြည့်ဖို့
    if latitude is None or longitude is None:
        gps_tags = {k: str(v) for k, v in tags.items() if "GPS" in k}
        logger.warning("Lat/Lon missing. Available GPS tags: %s", gps_tags)

    # 3. GPS Image Direction
    direction_tag = tags.get("GPS GPSImgDirection")
    if direction_tag:
        try:
            direction = rational_to_float(direction_tag.values[0])
            if direction is not None:
                direction %= 360.0
        except (IndexError, AttributeError, TypeError):
            direction = None

    # 4. GPS Accuracy (default to 50m if unavailable)
    accuracy = None
    accuracy_tag = tags.get("GPS GPSHPositioningError") or tags.get("GPS Tag 0x001F")
    if accuracy_tag:
        try:
            accuracy = rational_to_float(accuracy_tag.values[0])
        except (IndexError, AttributeError, TypeError):
            accuracy = None

    if accuracy is None:
        accuracy = 50.0

    # 5. Photo Timestamp
    timestamp = parse_exif_datetime(tags)

    return {
        "latitude": latitude,
        "longitude": longitude,
        # "direction": direction,
        "accuracy": accuracy,
        "timestamp": timestamp,
    }