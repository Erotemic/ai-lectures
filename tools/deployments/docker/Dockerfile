ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE} AS build
COPY wheelhouse/ /wheelhouse/
RUN python -m venv /opt/reader \
    && /opt/reader/bin/pip install --no-index --no-cache-dir --find-links /wheelhouse ailectures-reader

FROM ${PYTHON_IMAGE}
ENV PATH="/opt/reader/bin:${PATH}" PYTHONUNBUFFERED=1
COPY --from=build /opt/reader /opt/reader
WORKDIR /opt/handoff
COPY bootstrap.py manifest.json ./
RUN install -d -o 1000 -g 1000 /data
USER 1000:1000
EXPOSE 18701
ENTRYPOINT ["python", "/opt/handoff/bootstrap.py"]
CMD ["serve", "--installed-only", "--playback-only", "--host", "0.0.0.0"]
