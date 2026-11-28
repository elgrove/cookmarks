package com.cookmarks.app.api

import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query

interface CookmarksService {
    @GET("api/home")
    suspend fun home(): HomeData

    @POST("api/auth/login")
    suspend fun login(@Body body: LoginRequest): AuthMe

    @POST("api/auth/logout")
    suspend fun logout()

    @POST("api/auth/change-password")
    suspend fun changePassword(@Body body: PasswordChange)

    @GET("api/auth/me")
    suspend fun me(): AuthMe

    @GET("api/config")
    suspend fun config(): ConfigRead

    @PATCH("api/config")
    suspend fun updateConfig(@Body body: ConfigUpdate): ConfigRead

    @POST("api/tasks/book-keywords")
    suspend fun triggerBookKeywords(@Body body: BookKeywordTaskRequest): TaskRunAck

    @POST("api/tasks/dedup-keywords")
    suspend fun triggerKeywordDedup(): TaskRunAck

    @POST("api/tasks/calibre-sync")
    suspend fun triggerCalibreSync(): TaskRunAck

    @GET("api/users")
    suspend fun users(): List<UserRead>

    @POST("api/users")
    suspend fun createUser(@Body body: UserCreate): UserRead

    @DELETE("api/users/{id}")
    suspend fun deleteUser(@Path("id") id: String)

    @POST("api/users/{id}/password")
    suspend fun resetPassword(@Path("id") id: String, @Body body: PasswordReset)

    @GET("api/task-runs")
    suspend fun taskRuns(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
    ): List<TaskRun>

    @GET("api/books")
    suspend fun books(): List<BookSummary>

    @GET("api/books/{id}")
    suspend fun book(@Path("id") id: String): BookDetail

    @GET("api/books/{id}/recipe-index")
    suspend fun recipeIndex(@Path("id") id: String): List<RecipeIndexEntry>

    @PUT("api/books/{id}/reading")
    suspend fun updateReading(@Path("id") id: String, @Body body: ReadingUpdate): ReadingState

    @GET("api/reading-queue")
    suspend fun readingQueue(): List<QueuedBook>

    @PUT("api/books/{id}/queue")
    suspend fun queueBook(@Path("id") id: String): QueueState

    @DELETE("api/books/{id}/queue")
    suspend fun unqueueBook(@Path("id") id: String): QueueState

    @POST("api/books/{id}/seen")
    suspend fun markBookRead(@Path("id") id: String): BookReadState

    @DELETE("api/books/{id}/seen")
    suspend fun resetBookProgress(@Path("id") id: String): BookReadState

    @POST("api/books/{id}/extract")
    suspend fun triggerExtraction(@Path("id") id: String): TaskRun

    @GET("api/recipes")
    suspend fun searchRecipes(
        @Query("q") q: String = "",
        @Query("keyword") keywords: List<String> = emptyList(),
        @Query("seed") seed: Int = 0,
        @Query("limit") limit: Int = 30,
        @Query("offset") offset: Int = 0,
        @Query("all") all: Boolean = false,
    ): RecipeSearchResults

    @GET("api/recipes/semantic")
    suspend fun semanticSearch(
        @Query("q") q: String,
        @Query("limit") limit: Int = 30,
    ): SemanticSearchResults

    @GET("api/keywords")
    suspend fun keywords(@Query("limit") limit: Int = 50): List<KeywordSummary>

    @GET("api/recipes/{id}")
    suspend fun recipe(@Path("id") id: String): RecipeDetail

    @GET("api/recipes/{id}/similar")
    suspend fun similarRecipes(@Path("id") id: String): SimilarRecipes

    @POST("api/recipes/{id}/favourite")
    suspend fun toggleFavourite(@Path("id") id: String): FavouriteState

    @GET("api/recipes/{id}/lists")
    suspend fun recipeLists(@Path("id") id: String): List<ListMembership>

    @GET("api/lists")
    suspend fun lists(): List<ListSummary>

    @POST("api/lists")
    suspend fun createList(@Body body: ListCreate): ListSummary

    @GET("api/lists/{id}")
    suspend fun list(@Path("id") id: String): ListDetail

    @POST("api/lists/{id}/recipes")
    suspend fun addToList(@Path("id") id: String, @Body body: ListRecipeRef)

    @DELETE("api/lists/{listId}/recipes/{recipeId}")
    suspend fun removeFromList(@Path("listId") listId: String, @Path("recipeId") recipeId: String)

    @GET("api/game/deck")
    suspend fun gameDeck(
        @Query("seed") seed: Int = 0,
        @Query("limit") limit: Int = 30,
        @Query("offset") offset: Int = 0,
    ): GameDeckPage

    @POST("api/game/eligible")
    suspend fun gameEligible(@Body body: GameRecipeIds): GameRecipeIds

    @PUT("api/game/dismissals/{id}")
    suspend fun dismissRecipe(@Path("id") id: String): DismissState
}
