# Một image dùng chung cho các hàm Lambda của SoiBill (reader, ledger, consistency).
# Mỗi hàm chọn handler bằng ImageConfig.Command trong aws/template.yaml.
#
# Docker trong CloudShell dùng storage driver `vfs`: mỗi lớp image là một bản sao đầy đủ của hệ thống file
# (khoảng 0,6-1 GB một lớp). Vì vậy image này cố ý chỉ có MỘT lớp COPY và MỘT lớp RUN. Đừng tách thêm bước.
# Ba hàm dùng cùng Dockerfile nên lần build thứ hai và thứ ba lấy lại cache, không tốn thêm đĩa.
#
# Build context là thư mục gốc repo (SAM: DockerContext: ..). `.dockerignore` ở gốc repo giới hạn context
# đúng những file cần, nên `COPY . /tmp/ctx` chỉ chép vài MB.
FROM public.ecr.aws/lambda/python:3.12

ENV HOME=/tmp \
    OMP_NUM_THREADS=2
CMD ["handler_reader.handler"]

COPY . /tmp/ctx

# Cài thư viện (RapidOCR + ONNX Runtime cho OCR PP-OCRv5, pyyaml cho prompt và Brand_Template),
# đặt mã vào LAMBDA_TASK_ROOT, rồi tải sẵn model OCR (khoảng 13 MB) bằng đúng cấu hình của ocr.py.
# Lúc chạy Lambda chỉ cho ghi /tmp, nên model phải có sẵn trong image. RapidOCR chỉ nạp model nhận dạng
# khi phát hiện được dòng chữ, nên bước kiểm tra chạy OCR trên ảnh CÓ chữ (ocr.warm_up) và dừng build nếu
# thiếu file model nào (ocr.model_files_present).
RUN pip install --no-cache-dir -r /tmp/ctx/aws/lambda/requirements-reader.txt \
    && mkdir -p ${LAMBDA_TASK_ROOT}/aws/bedrock \
    && cp -r /tmp/ctx/src/soibill ${LAMBDA_TASK_ROOT}/soibill \
    && cp /tmp/ctx/aws/bedrock/prompts.yaml ${LAMBDA_TASK_ROOT}/aws/bedrock/prompts.yaml \
    && cp /tmp/ctx/aws/lambda/handler_reader.py /tmp/ctx/aws/lambda/handler_ledger.py /tmp/ctx/aws/lambda/handler_consistency.py /tmp/ctx/aws/lambda/handler_fusion.py /tmp/ctx/aws/lambda/handler_forensics.py /tmp/ctx/aws/lambda/orchestrator.py ${LAMBDA_TASK_ROOT}/ \
    && mkdir -p ${LAMBDA_TASK_ROOT}/models/forensics && cp /tmp/ctx/models/forensics/model.onnx ${LAMBDA_TASK_ROOT}/models/forensics/model.onnx \
    && rm -rf /tmp/ctx /root/.cache \
    && cd ${LAMBDA_TASK_ROOT} \
    && python -c "from soibill.bill_reader import ocr; texts = ocr.warm_up(); missing = ocr.model_files_present(); assert texts and not missing, (texts, missing); import os; os.environ['FORENSICS_NO_PRELOAD']='1'; import handler_ledger, handler_consistency, handler_fusion, handler_forensics, orchestrator; assert handler_forensics.model_path().is_file(), 'forensics model missing'; print('image ok', texts)"

# Không chứa khóa hay bí mật: cấu hình đến từ biến môi trường do template.yaml đặt.
