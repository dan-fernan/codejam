FROM public.ecr.aws/lambda/python:3.12

COPY --from=public.ecr.aws/docker/library/node:24-slim /usr/local/bin/node /usr/local/bin/node
COPY handler.py ${LAMBDA_TASK_ROOT}/

CMD ["handler.handler"]
