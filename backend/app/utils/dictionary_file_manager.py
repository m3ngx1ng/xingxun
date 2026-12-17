import os
import re


MAX_DICTIONARY_FILE_SIZE = 10 * 1024 * 1024
_DICTIONARY_NAME_RE = re.compile(r"^[\w][\w.-]*\.txt$", re.UNICODE)


class DictionaryFileError(ValueError):
    pass


def validate_dictionary_name(name):
    name = str(name or "").strip()
    if not name or len(name) > 128:
        raise DictionaryFileError("字典文件名长度必须在1到128个字符之间")
    if ".." in name or "/" in name or "\\" in name:
        raise DictionaryFileError("字典文件名不合法")
    if name.lower().endswith(".txt"):
        name = name[:-4] + ".txt"
    if not _DICTIONARY_NAME_RE.fullmatch(name):
        raise DictionaryFileError("字典文件名只允许中英文、数字、下划线、点和连字符，且必须以.txt结尾")
    return name


def get_dictionary_path(directory, name, must_exist=True):
    name = validate_dictionary_name(name)
    root = os.path.realpath(directory)
    path = os.path.join(root, name)
    resolved = os.path.realpath(path)
    if os.path.commonpath([root, resolved]) != root:
        raise DictionaryFileError("字典文件路径不合法")
    if must_exist and not os.path.isfile(path):
        raise DictionaryFileError("字典文件不存在")
    return path


def _normalize_content(content):
    content = str(content or "").replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in content:
        raise DictionaryFileError("字典文件不能包含空字节")
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_DICTIONARY_FILE_SIZE:
        raise DictionaryFileError("字典文件不能超过10MB")
    if content and not content.endswith("\n"):
        content += "\n"
    return content


def create_dictionary_file(directory, name, content=""):
    name = validate_dictionary_name(name)
    os.makedirs(directory, exist_ok=True)
    path = get_dictionary_path(directory, name, must_exist=False)
    normalized = _normalize_content(content)
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as file_obj:
            file_obj.write(normalized)
    except FileExistsError:
        raise DictionaryFileError("同名字典文件已存在")
    except Exception:
        if os.path.isfile(path):
            os.remove(path)
        raise
    return {"name": name, "size": os.path.getsize(path), "builtin": False}


def create_dictionary_from_upload(directory, filename, stream):
    name = validate_dictionary_name(filename)
    raw = stream.read(MAX_DICTIONARY_FILE_SIZE + 1)
    if len(raw) > MAX_DICTIONARY_FILE_SIZE:
        raise DictionaryFileError("字典文件不能超过10MB")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DictionaryFileError("字典文件必须使用UTF-8编码")
    return create_dictionary_file(directory, name, content)


def rename_dictionary_file(directory, old_name, new_name):
    old_path = get_dictionary_path(directory, old_name)
    new_name = validate_dictionary_name(new_name)
    new_path = get_dictionary_path(directory, new_name, must_exist=False)
    if os.path.exists(new_path):
        raise DictionaryFileError("新文件名已存在")
    os.rename(old_path, new_path)
    return {"name": new_name, "size": os.path.getsize(new_path), "builtin": False}


def delete_dictionary_file(directory, name):
    path = get_dictionary_path(directory, name)
    os.remove(path)
    return {"name": validate_dictionary_name(name)}
