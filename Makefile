.PHONY: ui demo eval test charts ryu clean

ui:
	python3 web/server.py --port 8090

demo:
	python3 evaluation/demo_simulation.py

eval:
	python3 evaluation/experiments.py

test:
	python3 -m unittest discover -s tests -v

charts:
	python3 evaluation/generate_charts.py

ryu:
	ryu-manager --observe-links veriheal/controller.py

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
