package desktop

import "sync"

type workers struct {
	ready         *sync.Cond
	limit, active int
}

func newWorkers(n int) *workers {
	return &workers{ready: sync.NewCond(&sync.Mutex{}), limit: n}
}

func (w *workers) resize(n int) {
	w.ready.L.Lock()
	w.limit = max(1, n)
	w.ready.Broadcast()
	w.ready.L.Unlock()
}

func (w *workers) acquire() {
	w.ready.L.Lock()
	for w.active >= w.limit {
		w.ready.Wait()
	}
	w.active++
	w.ready.L.Unlock()
}

func (w *workers) release() {
	w.ready.L.Lock()
	w.active--
	w.ready.Signal()
	w.ready.L.Unlock()
}

func (w *workers) do(fn func() error) error {
	w.acquire()
	defer w.release()
	return fn()
}

func (w *workers) each(n int, fn func(int)) {
	var group sync.WaitGroup
	for i := range n {
		w.acquire()
		group.Go(func() {
			defer w.release()
			fn(i)
		})
	}
	group.Wait()
}
