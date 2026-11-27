# Lambda container image cho handler_reader.handler (spec bill-reader, yêu cầu 3.6).
# OCR: PP-OCRv5 (det mobile + rec latin mobile) qua RapidOCR trên ONNX Runtime; không có PaddlePaddle.
# Build context phải là thư mục gốc repo (SAM: DockerContext: ..).
FROM public.ecr.aws/lambda/python:3.12

COPY aws/lambda/requirements-reader.txt /tmp/requirements-reader.txt
RUN pip install --no-cache-dir -r /tmp/requirements-reader.txt && rm /tmp/requirements-reader.txt

# Mã ứng dụng và prompt (extractor tìm $LAMBDA_TASK_ROOT/aws/bedrock/prompts.yaml).
COPY src/soibill ${LAMBDA_TASK_ROOT}/soibill
COPY aws/bedrock/prompts.yaml ${LAMBDA_TASK_ROOT}/aws/bedrock/prompts.yaml
COPY aws/lambda/handler_reader.py ${LAMBDA_TASK_ROOT}/handler_reader.py

# Tải sẵn model ONNX (khoảng 13 MB) vào thư mục của gói rapidocr lúc dựng image, với đúng cấu hình
# của ocr.py. Lúc chạy Lambda chỉ cho ghi /tmp, nên model phải có sẵn trong image.
# Chạy thử một ảnh trắng để chắc chắn model nạp được trước khi đẩy image.
RUN cd ${LAMBDA_TASK_ROOT} && python -c "import numpy as np; from soibill.bill_reader.ocr import _RapidOcrAdapter; _RapidOcrAdapter().predict(np.full((64, 256, 3), 255, np.uint8)); print('rapidocr models ok')"

ENV HOME=/tmp \
    OMP_NUM_THREADS=2

# Không chứa khóa hay bí mật: cấu hình đến từ biến môi trường do template.yaml đặt.
CMD ["handler_reader.handler"]
