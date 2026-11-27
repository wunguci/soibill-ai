# Lambda container image: PaddleOCR + ONNX Runtime
# Dùng cho handler_reader.handler (spec bill-reader, yêu cầu 3.6).
# Build context phải là thư mục gốc repo (SAM: DockerContext: ..).
#
# Các spec sau (forensics) có thể thêm image riêng; file này chỉ phục vụ Reader_Handler.
FROM public.ecr.aws/lambda/python:3.12

# libgomp1/libglib/libGL: PaddleOCR kéo theo OpenCV và OpenMP. Image Lambda dựa trên AL2023 (dnf).
RUN dnf install -y mesa-libGL glib2 libgomp && dnf clean all && rm -rf /var/cache/dnf

COPY aws/lambda/requirements-reader.txt /tmp/requirements-reader.txt
RUN pip install --no-cache-dir -r /tmp/requirements-reader.txt \
    # PaddleOCR kéo opencv-python (cần GUI libs); bản headless đủ cho suy luận.
    && pip uninstall -y opencv-python opencv-contrib-python || true \
    && pip install --no-cache-dir "opencv-python-headless<5" \
    && rm /tmp/requirements-reader.txt

# Mô hình PP-OCRv5 (latin) tải sẵn lúc dựng image vào /opt/paddlex.
# Lambda chỉ cho ghi dưới /tmp, nên không thể tải mô hình lúc chạy; thư mục này chỉ đọc.
# PaddleOCR 3.x (PaddleX) đọc PADDLE_PDX_CACHE_HOME (mặc định ~/.paddlex).
ENV PADDLE_PDX_CACHE_HOME=/opt/paddlex \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
# Cấu hình khởi tạo phải trùng src/soibill/bill_reader/ocr.py (_default_factory).
RUN python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='latin', ocr_version='PP-OCRv5', device='cpu', use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)" \
    && test -d /opt/paddlex/official_models

# Thư viện ghi cache/cấu hình tạm ở HOME; Lambda chỉ cho ghi /tmp.
ENV HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib \
    OMP_NUM_THREADS=2

# Mã ứng dụng và prompt (extractor tìm $LAMBDA_TASK_ROOT/aws/bedrock/prompts.yaml).
COPY src/soibill ${LAMBDA_TASK_ROOT}/soibill
COPY aws/bedrock/prompts.yaml ${LAMBDA_TASK_ROOT}/aws/bedrock/prompts.yaml
COPY aws/lambda/handler_reader.py ${LAMBDA_TASK_ROOT}/handler_reader.py

# Không chứa khóa hay bí mật: cấu hình đến từ biến môi trường do template.yaml đặt.
CMD ["handler_reader.handler"]
