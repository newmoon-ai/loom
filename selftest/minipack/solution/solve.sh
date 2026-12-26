#!/bin/bash
# 参考解：必须拿 1.0
cat > /workspace/greet.sh <<'S'
#!/bin/bash
case ${1-} in
  "") echo "usage: greet.sh NAME" >&2; exit 2 ;;
  --version) echo "greet 1.0" ;;
  *) echo "hello $1" ;;
esac
S
chmod +x /workspace/greet.sh
