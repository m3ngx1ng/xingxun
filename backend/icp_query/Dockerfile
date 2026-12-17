FROM python:3.11-slim

WORKDIR /icp_Api

COPY . /icp_Api/

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_FALLBACK_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir \
        --index-url "${PIP_INDEX_URL}" \
        --timeout 60 \
        --retries 10 \
        -r requirements.txt || \
    pip install --no-cache-dir \
        --index-url "${PIP_FALLBACK_INDEX_URL}" \
        --timeout 60 \
        --retries 10 \
        -r requirements.txt

EXPOSE 16181

CMD ["python3", "icpApi.py"]
