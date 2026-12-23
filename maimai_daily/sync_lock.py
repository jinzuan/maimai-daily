"""共享的可重入锁：watcher 线程与 admin HTTP 线程串行读写 state/world。"""
import threading

STATE_LOCK = threading.RLock()
