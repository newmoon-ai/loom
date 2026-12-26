"""CPU-only, pinned language runtimes for the public linux/amd64 solver.

Only runtime files cross into the solver. No author image, package registry,
machine-specific tag, or project content participates in the runtime stage.
"""

# Public multi-platform digest and expected linux/amd64 config digest.
PINS={
    'javascript':(
        'docker.io/library/node@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070',
        'sha256:7dfa97071740a6730106eca79b14d317ab14856f0f1e0ada9e911f50f1ddfaa9'),
    'php':(
        'docker.io/library/php@sha256:97629426f6d3c1ba775118d436d47081b91b2be1e78f5d2beddf379c845ab990',
        'sha256:adca1bd90ee1a4402dd8e614543e15e040e9f4b2048841b895cf4be6a43678eb'),
    'java':(
        'docker.io/library/maven@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320',
        'sha256:be15c983f424d4cc583651a8af84fb8acc43c96a8306b7e8f8a8e93d5d93f7fb'),
    'csharp':(
        'mcr.microsoft.com/dotnet/sdk@sha256:75e4e163eab3277548a21815b44d3ac4aef3ecfd86150ab7543ba9074555dc2e',
        'sha256:e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229'),
}


def stage(key):
    pin,config=PINS[key]
    name=pin.split('@')[0].split('/')[-1]
    return dict(pin=pin,config=config,arg='RUNTIME_BASE',
                alias='p19-public/'+name+':sha-'+config[7:23])


def layer(key):
    """Return copy instructions, environment additions and a real build probe."""
    if key=='javascript':
        return (
            'Node.js 22.24.0, Python 3 and Git',
            'COPY --from=runtime /usr/local/ /opt/node/\n'
            'RUN --network=none set -eu; for x in node npm npx; do ln -s /opt/node/bin/$x /usr/local/bin/$x; done\n',
            'NPM_CONFIG_OFFLINE=true NPM_CONFIG_UPDATE_NOTIFIER=false',
            'test "$(node --version)" = v22.24.0; HOME=/tmp npm --version')
    if key=='php':
        return (
            'PHP CLI 8.4.29, Python 3 and Git',
            'COPY --from=runtime /usr/local/bin/php /usr/local/bin/php\n'
            'COPY --from=runtime /usr/lib/x86_64-linux-gnu/libonig.so.5* /usr/lib/x86_64-linux-gnu/\n'
            'COPY --from=runtime /usr/lib/x86_64-linux-gnu/libargon2.so.1 /usr/lib/x86_64-linux-gnu/\n'
            'COPY --from=runtime /usr/share/doc/libonig5/ /usr/share/doc/libonig5/\n'
            'COPY --from=runtime /usr/share/doc/libargon2-1/ /usr/share/doc/libargon2-1/\n',
            '',
            "php -r 'exit(PHP_VERSION === \"8.4.29\" && extension_loaded(\"mbstring\") ? 0 : 1);'")
    if key=='java':
        return (
            'OpenJDK 21.0.12.1, Python 3 and Git',
            'COPY --from=runtime /opt/java/openjdk/ /opt/java/openjdk/\n'
            'RUN --network=none set -eu; for x in /opt/java/openjdk/bin/*; do ln -s "$x" /usr/local/bin/; done\n',
            'JAVA_HOME=/opt/java/openjdk PATH=/opt/java/openjdk/bin:$PATH',
            'test "$(javac -version)" = "javac 21.0.12.1"; java --version')
    if key=='csharp':
        return (
            '.NET SDK 10.0.405, Python 3 and Git',
            'COPY --from=runtime /usr/share/dotnet/ /usr/share/dotnet/\n'
            'RUN --network=none set -eu; printf "%s\\n" \'#!/bin/sh\' '
            '\'export DOTNET_ROOT=/usr/share/dotnet DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1\' '
            '\'export DOTNET_GENERATE_ASPNET_CERTIFICATE=false DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE=true\' '
            '\'exec /usr/share/dotnet/dotnet "$@"\' > /usr/local/bin/dotnet; chmod 755 /usr/local/bin/dotnet\n',
            'DOTNET_ROOT=/usr/share/dotnet '
            'DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_GENERATE_ASPNET_CERTIFICATE=false '
            'DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE=true '
            'NUGET_XMLDOC_MODE=skip',
            'test "$(HOME=/tmp dotnet --version)" = 10.0.405')
    raise ValueError('unsupported runtime')


def source(base):
    if 'runtime' not in base:
        return ''
    cfg=base['runtime']
    return f"ARG {cfg['arg']}={cfg['pin']}\nFROM ${cfg['arg']} AS runtime\n"


def install(key):
    return layer(key)[1] if key in PINS else ''
