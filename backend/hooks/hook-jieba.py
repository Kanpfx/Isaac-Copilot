from PyInstaller.utils.hooks import collect_data_files

# The runtime only uses CPU search segmentation with the default dictionary.
datas = collect_data_files("jieba", includes=["dict.txt"])
