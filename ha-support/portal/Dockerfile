FROM python:3.13-alpine
# certbot + its Cloudflare plugin sign the boxes' phone certificates (DNS-01; the boxes make the keys)
RUN pip install --no-cache-dir "aiohttp>=3.11,<4" certbot certbot-dns-cloudflare && adduser -D -u 1000 portal
COPY app /app
USER portal
ENV PORTAL_DATA=/data PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "/app/portal.py"]
