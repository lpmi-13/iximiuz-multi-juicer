FROM ghcr.io/iximiuz/labs/rootfs@sha256:113a84bc79e81bf6ccb08760ad1996fd091834c7f86283a1bae5e4f851fcb2d6

USER root
# Let each boot generate its own cluster credentials.
RUN sed -i '/^K3S_TOKEN=/d' /etc/systemd/system/k3s.service.env
COPY images.tar multi-juicer-8.0.0-local-unreleased.tgz values-lab.yaml nodeport.yaml deploy.sh smoke.py build.txt SHA256SUMS /opt/multi-juicer-lab/
