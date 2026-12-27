"""단일 진입점: GUI / Origin worker / 창 없는 자가 점검(--selftest). 보통은 run.bat 또는 python -m eisstudio 로 실행한다."""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--origin-worker":
        # 내부 Origin worker (단독 실행형으로 묶었을 때 자신을 다시 실행하는 경로)
        from eisstudio.origin.worker import main
        sys.exit(main([sys.argv[0], sys.argv[2]]))
    if len(sys.argv) > 3 and sys.argv[1] == "--selftest":
        from eisstudio.selftest import run
        sys.exit(run(sys.argv[2], sys.argv[3], with_origin="--with-origin" in sys.argv[4:]))
    from eisstudio.ui.main_window import run_app
    sys.exit(run_app(sys.argv))
