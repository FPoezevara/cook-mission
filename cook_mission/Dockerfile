# Image de base multi-architecture officielle, avec Python deja installe.
# Depuis Supervisor 2026.04.0, le Superviseur ne passe plus BUILD_FROM : un FROM fixe est la
# forme recommandee, et le build.yaml qui fournissait cette valeur est deprecie.
FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

ENV LANG=C.UTF-8 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt /tmp/requirements.txt
# Les dependances de compilation sont installees en paquet virtuel puis retirees : si une roue
# binaire manque pour cette version de Python, pip compile depuis les sources plutot que d'echouer,
# et l'image ne garde pas la chaine de compilation.
RUN apk add --no-cache --virtual .build gcc musl-dev libffi-dev \
    && pip3 install --no-cache-dir --break-system-packages -r /tmp/requirements.txt \
    && apk del .build \
    && rm /tmp/requirements.txt

COPY app/ /opt/cook_mission/app/
COPY vocabulaire/ /opt/cook_mission/vocabulaire/
COPY web/ /opt/cook_mission/web/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

LABEL io.hass.name="Cook Mission" io.hass.type="addon"

CMD [ "/run.sh" ]
