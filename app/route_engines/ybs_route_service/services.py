import requests
from app.config import settings

def get_route_by_foot(
    lon1,
    lat1,
    lon2,
    lat2
):
    url = (
        f"{settings.OSRM_FOOT_URL}/route/v1/foot/"
        f"{lon1},{lat1};{lon2},{lat2}"
        "?overview=full"
        "&geometries=geojson"
    )

    r = requests.get(url, timeout=10)
    r.raise_for_status()

    data = r.json()

    if not data.get("routes"):
        return None

    return data["routes"][0]

#================Author by;=====================#
#   ┓ ┏┏┓┳  ┏┓┓┏┓┏┏┓  ┓┏┓┓┏┏┓┓ ┏  ┳┓┏┓┳┳┓┏┓     #
#   ┃┃┃┣┫┃  ┃┃┣┫┗┫┃┃  ┃┫ ┗┫┣┫┃┃┃  ┃┃┣┫┃┃┃┃┓     #
#   ┗┻┛┛┗┻  ┣┛┛┗┗┛┗┛  ┛┗┛┗┛┛┗┗┻┛  ┛┗┛┗┻┛┗┗┛     #
#===============================================#  

