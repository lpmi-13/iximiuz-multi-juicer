# Disk image for the public playground: stock K3s with the Multi Juicer images preloaded.
# publish.sh builds it, pushes it and pins it in manifest.yaml.
FROM ghcr.io/iximiuz/labs/rootfs:ubuntu-k3s-bare-0c95923d@sha256:f0a8df1a99ff2c7fce5ebc2c75250336b9c6b038709ccc2386c5086a1937027b AS base

FROM base AS images
USER root
WORKDIR /bundle
ARG MULTI_JUICER_VERSION
# The chart names the Juice Shop version it was released with.
RUN chart=oci://ghcr.io/juice-shop/multi-juicer/helm/multi-juicer; \
    set -eu; \
    helm show values "$chart" --version "$MULTI_JUICER_VERSION" > values.yaml; \
    crane pull --platform linux/amd64 \
      "$(yq .repository values.yaml):v$MULTI_JUICER_VERSION" \
      "docker.io/$(yq '.config.juiceShop | .image + ":" + .tag' values.yaml)" \
      images.tar

FROM base
USER root
# Let each boot generate its own cluster credentials.
RUN sed -i '/^K3S_TOKEN=/d' /etc/systemd/system/k3s.service.env
# K3s loads image archives from this directory when it starts.
COPY --from=images /bundle/images.tar /var/lib/rancher/k3s/agent/images/multi-juicer.tar
