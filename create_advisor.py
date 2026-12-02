import getpass

from app import create_advisor_account, initialize_database


def main():
    initialize_database()
    username = input("Tên đăng nhập cố vấn: ").strip()
    password = getpass.getpass("Mật khẩu (ít nhất 8 ký tự): ")
    confirmation = getpass.getpass("Nhập lại mật khẩu: ")
    if password != confirmation:
        print("Hai mật khẩu không khớp.")
        return 1

    error = create_advisor_account(username, password)
    if error:
        print(error)
        return 1
    print("Đã tạo tài khoản cố vấn.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
