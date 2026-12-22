# Statický web. Žádný Node v běhu, žádná databáze, žádný stav na disku.
# Kontext buildu musí být kořen repozitáře — obraz potřebuje i deploy/nginx/.
# (Při nasazení `filip` to byla první ze tří vad, které našel až ostrý běh.)

FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.ts index.html ./
COPY src ./src
RUN npm run build

FROM nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
# Bod 7 kontraktu: obraz v sobě nese commit, ze kterého je. Bez toho ani
# /health, ani HTTP 200 nedokazují, že neběží verze z minula.
ARG VERZE=neznama
ENV VERZE=${VERZE}
# Opravy OS balíčků, které základní obraz ještě nemá: 22. 12. 2026 měl
# busybox r31 se třemi HIGH, oprava r35 už byla v Alpine (sken V2,
# platform/docs/BEZPECNOST-DOHLED.md). Stojí za `ARG VERZE`, aby buildx
# nevzal vrstvu z cache a upgrade se pustil při každém buildu.
RUN apk upgrade --no-cache
ENV PORT=8080

COPY deploy/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
RUN printf '%s\n' "$VERZE" > /usr/share/nginx/html/verze.txt

# Bez roota (S2, 22. 12. 2026): master nginxu jinak běží jako root. Image
# má uživatele `nginx` (101); stačí mu dát mezipaměť, adresář konfigurace
# (šablony se do něj rozbalují při startu) a pid mimo /run. Port 8080
# root nepotřebuje.
RUN sed -i -e '/^user /d' -e 's,^pid .*,pid /tmp/nginx.pid;,' /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /var/cache/nginx /etc/nginx/conf.d
USER nginx

EXPOSE 8080
