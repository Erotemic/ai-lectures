ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE} AS build
WORKDIR /src
COPY ailectures/ ./
RUN python -m venv /opt/reader \
    && /opt/reader/bin/pip install --no-cache-dir .

FROM ${PYTHON_IMAGE}
ENV PATH="/opt/reader/bin:${PATH}" PYTHONUNBUFFERED=1
COPY --from=build /opt/reader /opt/reader
WORKDIR /opt/reader
USER 1000:1000
EXPOSE 18701
ENTRYPOINT ["python", "-m", "ailectures"]
CMD ["--library", "/library", "serve", "--installed-only", "--playback-only", "--host", "0.0.0.0"]
