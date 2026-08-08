import argparse
import getpass
import os
import sys
from pathlib import Path


def _load_local_env() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _repository():
    _load_local_env()
    from .repository import EloRepository

    return EloRepository()


def _cli_actor() -> str:
    return f"CLI:{getpass.getuser()}"


def create_admin(username: str) -> int:
    password = getpass.getpass("Contraseña nueva: ")
    confirmation = getpass.getpass("Repite la contraseña: ")
    if password != confirmation:
        print("Error: las contraseñas no coinciden.", file=sys.stderr)
        return 1
    try:
        repo = _repository()
        row = repo.create_admin(username, password)
        repo.append_audit(_cli_actor(), "admin.create")
        print(f"Administrador creado: {row['username']}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def show_admins() -> int:
    try:
        rows = _repository().list_admins()
        if not rows:
            print("No hay administradores registrados.")
            return 0
        print(f"{'USUARIO':<30} {'ACTIVO':<8} CREADO")
        for row in rows:
            active = "Sí" if str(row.get("active", "1")) != "0" else "No"
            print(
                f"{str(row.get('username', '')):<30} "
                f"{active:<8} {row.get('created_at', '')}"
            )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def delete_admin(username: str) -> int:
    answer = input(
        f"Escribe ELIMINAR para borrar al administrador {username}: "
    ).strip()
    if answer != "ELIMINAR":
        print("Operación cancelada.")
        return 1
    try:
        repo = _repository()
        repo.delete_admin_permanently(username)
        repo.append_audit(_cli_actor(), "admin.delete")
        print(f"Administrador eliminado: {username}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m l4d2_elo",
        description="Administración local de cuentas Admin de L5L.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser(
        "crear-admin",
        help="Crea una cuenta administradora.",
    )
    create.add_argument("usuario")

    commands.add_parser(
        "ver-admins",
        help="Lista administradores sin mostrar contraseñas ni hashes.",
    )

    delete = commands.add_parser(
        "borrar-admin",
        help="Elimina una cuenta administradora.",
    )
    delete.add_argument("usuario")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "crear-admin":
        return create_admin(args.usuario)
    if args.command == "ver-admins":
        return show_admins()
    if args.command == "borrar-admin":
        return delete_admin(args.usuario)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
