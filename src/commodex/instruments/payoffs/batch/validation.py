def positive_size(size, name):
    if type(size) is not int or size < 1:
        raise ValueError(f"{name} must be a positive integer")
    return size
