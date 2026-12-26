def test_health_reaches_the_database(run_with_api):
    async def check(client, session) -> None:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    run_with_api(check)
